"""从公开 URL 的命令行入口到真实 TXT 文件，使用内存内的两页虚构响应。"""

import io
import json
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from urllib.response import addinfourl

import wx_album

SCRIPT = Path(__file__).with_name("wx_album.py")
ALBUM = "https://mp.weixin.qq.com/mp/appmsgalbum?__biz=example&album_id=12"


def row(number):
    return {
        "msgid": str(number), "itemidx": "1", "pos_num": str(number),
        "title": f"笔记{number}", "create_time": "1700000000",
        "url": f"https://mp.weixin.qq.com/s?__biz=example&mid={number}&idx=1&sn=a%2Bb&chksm=x%2Fy",
    }


class AlbumCommandTests(unittest.TestCase):
    def run_command(self, argv, blocked=None):
        requested = []

        def respond(opener, request, *args, **kwargs):
            url = request if isinstance(request, str) else request.full_url
            params = parse_qs(urlsplit(url).query)
            headers = Message()
            if urlsplit(url).path == "/mp/appmsgalbum":
                cursor = params.get("begin_msgid")
                if cursor:
                    self.assertEqual((cursor, params.get("begin_itemidx")), (["20"], ["1"]))
                numbers = range(20, 29) if cursor else range(1, 21)
                data = {"base_resp": {"ret": 0}, "getalbum_resp": {
                    "base_info": {"nickname": "样本资料室", "title": "笔记", "article_count": "28"},
                    "article_list": [row(i) for i in numbers], "continue_flag": "0" if cursor else "1"}}
                body = json.dumps(data, ensure_ascii=False)
                headers["Content-Type"] = "application/json; charset=utf-8"
            else:
                number = int(params["mid"][0])
                requested.append(number)
                self.assertEqual(url, row(number)["url"])
                body = f'<span id="js_name">样本资料室</span><div id="js_content"><p>第{number}段<img data-src="sample">末尾</p></div>'
                if number == blocked:
                    body = "<p>环境异常</p><p>当前环境异常，完成验证后即可继续访问。</p>"
                headers["Content-Type"] = "text/html; charset=utf-8"
            return addinfourl(io.BytesIO(body.encode("utf-8")), headers, url, code=200)

        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("urllib.request.OpenerDirector.open", respond), patch("time.sleep"), \
                patch.object(sys, "argv", [str(SCRIPT), *argv]), redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                runpy.run_path(str(SCRIPT), run_name="__main__")
                code = 0
            except SystemExit as stop:
                code = stop.code or 0
        return code, requested, stdout.getvalue() + stderr.getvalue()

    def test_directory_partial_export_and_retry(self):
        code, reads, report = self.run_command(["album", ALBUM, "--show", "3"])
        self.assertEqual(code, 0, report)
        self.assertEqual(reads, [])
        with tempfile.TemporaryDirectory() as temp:
            cmd = ["fetch", ALBUM, "-o", temp, "--reverse", "--limit", "3", "--keep-index"]
            code, reads, report = self.run_command(cmd, blocked=27)
            self.assertNotEqual(code, 0, report)
            self.assertEqual(reads, [28, 27])
            folder = Path(temp)
            saved = list(folder.rglob("*.txt"))
            self.assertEqual(len(saved), 1, report)
            self.assertTrue(saved[0].name.startswith("028"))
            initial_bytes = saved[0].read_bytes()
            code, _, report = self.run_command(cmd)
            self.assertEqual(code, 0, report)
            self.assertEqual(saved[0].read_bytes(), initial_bytes)
            files = sorted(folder.rglob("*.txt"))
            self.assertEqual([p.name[:3] for p in files], ["026", "027", "028"])
            for number, file in zip(range(26, 29), files):
                txt = file.read_text(encoding="utf-8")
                self.assertIn(row(number)["url"], txt)
                self.assertIn("样本资料室", txt)
                self.assertIn(f"第{number}段[图片]末尾", txt)

    def test_saved_article_probe_and_export_without_network(self):
        html = """<meta property="og:title" content="短文"><div id="js_content">一段正文。</div>
            <script>var album_info_list = [
            {title:'甲',link:'https://mp.weixin.qq.com/mp/appmsgalbum?__biz=example&amp;album_id=11'},
            {title:'乙',albumId:'22'}]; var biz = 'example';</script>
            <p>#只是话题</p>"""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "source.html"
            path.write_text(html, encoding="utf-8")
            code, reads, report = self.run_command(["probe", "--html", str(path)])
            self.assertEqual(code, 0, report)
            self.assertEqual(reads, [])
            self.assertIn("album_id=11", report)
            self.assertIn("album_id=22", report)
            code, reads, report = self.run_command(["fetch", row(3)["url"], "--html", str(path), "-o", folder])
            self.assertEqual((code, reads), (0, []), report)
            self.assertIn("一段正文。", (Path(folder) / "短文.txt").read_text(encoding="utf-8"))
        self.assertEqual(wx_album.discover('<p>#无合集</p>', row(3)["url"]), [])
        encoded = "<script>var biz = 'sample%3D'; var album_info_list = [{title:'系列', albumId:'22'}];</script>"
        link = wx_album.discover(encoded, "https://mp.weixin.qq.com/s/short")[0][1]
        self.assertEqual(parse_qs(urlsplit(link).query)["__biz"], ["sample="])

    def test_platform_positions_and_singleton_page(self):
        first, second = row(1), row(2)
        first.update(pos_num="12", create_time="1800000000")
        second.update(pos_num="17", create_time="1000000000")
        def page(items, flag):
            return json.dumps({"base_resp": {"ret": 0}, "getalbum_resp": {"base_info": {"article_count": "2"},
                              "article_list": items, "continue_flag": flag}}), ALBUM
        reader = wx_album.Reader()
        with patch.object(reader, "read", side_effect=[page([first], "1"), page(second, "0")]):
            album = wx_album.read_album(ALBUM, reader)
        self.assertEqual([item.position for item in album.entries], [12, 17])
        with patch.object(reader, "read", side_effect=[page([first], "1"), page([first], "1")]):
            with self.assertRaisesRegex(ValueError, "游标"):
                wx_album.read_album(ALBUM, reader)
        with patch.object(reader, "read", return_value=page([first], "0")):
            with self.assertRaisesRegex(ValueError, "实际取得 1"):
                wx_album.read_album(ALBUM, reader)

    def test_signed_link_preserved_and_file_collision(self):
        url = row(1)["url"]
        self.assertEqual(wx_album.public_url(url + "&key=sample&sessionid=sample"), url)
        with self.assertRaises(ValueError):
            wx_album.public_url("https://example.org/s/test")
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            path = Path(folder) / "同名.txt"
            for number in (1, 2):
                src = row(number)["url"]
                content = f"标题：同名\n公众号：示例\n发布时间：未知\n原文链接：{src}\n合集位置：单篇\n\n内文{number}\n"
                self.assertTrue(wx_album.write_txt(path, src, content))
                self.assertFalse(wx_album.write_txt(path, src, content))
            files = list(Path(folder).glob("*.txt"))
            self.assertEqual(len(files), 2)
            self.assertIn("内文1", path.read_text(encoding="utf-8"))

    def test_old_markdown_entry_lists_album_without_reading_articles(self):
        import fetch
        album = wx_album.Album("示例", "资料室", [wx_album.Entry(17, row(1)["url"], "目录条目")])
        with patch("wx_album.read_album", return_value=album), patch.object(fetch, "fetch_fast") as single:
            markdown, _, mode = fetch.fetch(ALBUM)
        self.assertEqual(mode, "album")
        self.assertIn("017", markdown)
        self.assertIn(row(1)["url"], markdown)
        single.assert_not_called()

    def test_album_verification_response_is_not_an_empty_directory(self):
        reader = wx_album.Reader()
        warning = "<p>环境异常</p><p>当前环境异常，完成验证后即可继续访问。</p>"
        with patch.object(reader, "read", return_value=(warning, ALBUM)):
            with self.assertRaisesRegex(ValueError, "微信要求验证"):
                wx_album.read_album(ALBUM, reader)
