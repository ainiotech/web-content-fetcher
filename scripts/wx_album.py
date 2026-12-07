"""从公众号文章发现公开合集，列目录，或将选中的文章保存为 UTF-8 TXT。"""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path, PureWindowsPath
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, unquote_plus, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from wechat_article import album_candidates, inspect_page, parse_article


HOST = "mp.weixin.qq.com"
ALBUM_PATH = "/mp/appmsgalbum"
ENDPOINT = f"https://{HOST}{ALBUM_PATH}"
SESSION_PARAMS = {"uin", "key", "pass_ticket", "wxtoken", "appmsg_token", "token", "access_token", "sessionid", "authkey"}
ERRORS = (ValueError, OSError, URLError)


def public_url(value: str) -> str:
    parts = urlsplit(value.strip().replace("&amp;", "&"))
    if (parts.scheme not in ("http", "https") or parts.hostname != HOST or
            parts.username is not None or parts.password is not None or parts.port not in (None, 80, 443)):
        raise ValueError("需要微信公众平台的公开分享链接。")
    path = parts.path.rstrip("/")
    if path == "/mp/wappoc_appmsgcaptcha":
        raise PermissionError("微信要求验证，已停止读取。")
    if path not in ("/s", "/mp/appmsg/show", ALBUM_PATH) and not path.startswith("/s/"):
        raise ValueError("链接未指向公众号文章或合集。")
    # 仅丢弃会话字段，保留原文查询的次序、编码、签名以及片段。
    public = [pair for pair in parts.query.split("&") if unquote_plus(pair.partition("=")[0]).lower() not in SESSION_PARAMS]
    return urlunsplit(("https", HOST, parts.path, "&".join(public), parts.fragment))


def album_ids(url: str) -> tuple[str, str]:
    parts = urlsplit(public_url(url))
    params = parse_qs(parts.query)
    biz = params.get("__biz", [""])[0]
    aid = params.get("album_id", [""])[0]
    if parts.path.rstrip("/") != ALBUM_PATH or not biz or not aid.isdecimal():
        raise ValueError("请提供带 __biz 和 album_id 的合集分享链接。")
    return biz, aid


class PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, public_url(newurl))


class Reader:
    """串行发送普通 GET，不携带登录态。"""

    def __init__(self, timeout=20):
        self.opener = build_opener(PublicRedirect())
        self.next_request = 0.0
        self.timeout = timeout

    def read(self, url: str) -> tuple[str, str]:
        delay = self.next_request - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        self.next_request = time.monotonic() + 1
        request = Request(public_url(url), headers={"User-Agent": "web-content-fetcher/1.0", "Accept": "application/json,text/html"})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                final_url = public_url(response.geturl())
                return response.read().decode(response.headers.get_content_charset() or "utf-8-sig"), final_url
        except HTTPError as error:
            if error.code in (401, 403, 429):
                raise PermissionError(f"微信返回 HTTP {error.code}，已停止读取。") from error
            raise


def discover(html: str, source: str) -> list[tuple[str, str]]:
    candidates, page_biz = album_candidates(html, source)
    biz = parse_qs(urlsplit(source).query).get("__biz", [unquote(page_biz)])[0]
    found = {}
    for title, link, aid in candidates:
        target = urljoin(source, link) if link else ENDPOINT + "?" + urlencode({"__biz": biz, "album_id": aid})
        try:
            owner, album = album_ids(target)
        except (ValueError, PermissionError):
            continue
        canonical = ENDPOINT + "?" + urlencode({"action": "getalbum", "__biz": owner, "album_id": album})
        if not found.get(canonical):
            found[canonical] = title.strip()
    return [(title or "未命名合集", url) for url, title in found.items()]


@dataclass
class Entry:
    position: int
    url: str
    title: str = ""
    published: str = ""
    paid: bool = False


@dataclass
class Album:
    title: str
    account: str
    entries: list[Entry]


def one_line(value) -> str:
    return " ".join(str(value or "").split())


def date_text(value) -> str:
    if not str(value or "").isdigit():
        return ""
    try:
        return datetime.fromtimestamp(int(value), timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S +08:00")
    except (OSError, OverflowError, ValueError):
        return ""


def read_album(url: str, reader: Reader) -> Album:
    biz, aid = album_ids(url)
    query = {"action": "getalbum", "__biz": biz, "album_id": aid, "f": "json", "count": "20", "is_reverse": "0"}
    result = Album("", "", [])
    identities, cursors = set(), set()
    positions = []
    total = None
    page_number = 0
    while True:
        page_number += 1
        try:
            raw, final = reader.read(ENDPOINT + "?" + urlencode(query))
            raw = raw.lstrip("\ufeff \t\r\n")
            if raw.startswith("<"):
                inspect_page(raw, final)
                raise ValueError("微信返回了网页，未获得合集目录。")
            data = json.loads(raw)
            if not isinstance(data, dict) or not isinstance(data.get("base_resp"), dict):
                raise ValueError("无法识别目录响应。")
            if str(data["base_resp"].get("ret")) != "0":
                raise ValueError(f"微信目录返回错误码 {data['base_resp'].get('ret')}。")
            page = data.get("getalbum_resp")
            if not isinstance(page, dict) or str(page.get("continue_flag")) not in ("0", "1"):
                raise ValueError("目录缺少有效的分页状态。")
            meta = page.get("base_info") or {}
            if not isinstance(meta, dict):
                raise ValueError("合集信息格式异常。")
            if str(meta.get("needpay")) == "1":
                raise PermissionError("该合集要求付费。")
            result.title = result.title or one_line(meta.get("title"))
            result.account = result.account or one_line(meta.get("nickname"))
            if str(meta.get("article_count", "")).isdigit():
                total = int(meta["article_count"])
            rows = page.get("article_list")
            if isinstance(rows, dict) and "url" in rows:
                rows = [rows]
            elif isinstance(rows, dict):
                rows = list(rows.values())
            if rows is None and total == 0:
                rows = []
            if not isinstance(rows, list):
                raise ValueError("目录缺少文章列表。")

            cursor = None
            before = len(identities)
            for item in rows:
                if not isinstance(item, dict) or not all(item.get(k) for k in ("msgid", "itemidx", "url")):
                    raise ValueError("目录条目缺少文章链接或标识。")
                cursor = (str(item["msgid"]), str(item["itemidx"]))
                if cursor in identities:
                    continue
                link = public_url(urljoin(ENDPOINT, item["url"]))
                if urlsplit(link).path.rstrip("/") == ALBUM_PATH:
                    raise ValueError("文章链接指回了合集目录。")
                identities.add(cursor)
                position = str(item.get("pos_num") or "")
                positions.append(int(position) if position.isdecimal() and int(position) > 0 else None)
                result.entries.append(Entry(len(result.entries) + 1, link, one_line(item.get("title")),
                                            date_text(item.get("create_time")), str(item.get("is_pay_subscribe")) == "1"))
            if str(page["continue_flag"]) == "0":
                if total is not None and len(identities) != total:
                    raise ValueError(f"目录声明 {total} 篇，实际取得 {len(identities)} 个不同条目。")
                break
            if not cursor or cursor in cursors or len(identities) == before:
                raise ValueError("分页游标停止推进。")
            cursors.add(cursor)
            query.update(begin_msgid=cursor[0], begin_itemidx=cursor[1])
        except ERRORS as exc:
            raise ValueError(f"合集第 {page_number} 页读取失败，已取得 {len(identities)} 条。{exc}") from exc
    # 平台提供了完整、唯一的一组序号时采用它们，包括中间的空号。
    if all(p is not None for p in positions) and len(set(positions)) == len(positions):
        for entry, position in zip(result.entries, positions):
            entry.position = position
    return result


def article_id(url: str) -> str:
    parts = urlsplit(url)
    params = parse_qs(parts.query)
    if all(params.get(k) for k in ("__biz", "mid", "idx")):
        return " ".join(params[k][0] for k in ("__biz", "mid", "idx"))
    if parts.path.startswith("/s/"):
        return parts.path
    return url.partition("#")[0]


def same_article(path: Path, url: str) -> bool:
    try:
        with path.open(encoding="utf-8") as handle:
            header = [handle.readline(16384).strip() for _ in range(5)]
    except (FileNotFoundError, UnicodeDecodeError, IsADirectoryError):
        return False
    source = next((line.removeprefix("原文链接：") for line in header if line.startswith("原文链接：")), "")
    return bool(source and article_id(source) == article_id(url))


def write_txt(path: Path, article_url: str, content: str) -> bool:
    identity = hashlib.sha256(article_id(article_url).encode()).hexdigest()[:12]
    targets = (path, path.with_name(f"{path.stem}_{identity}.txt"))
    scratch = None
    try:
        for target in targets:
            if target.exists():
                if same_article(target, article_url):
                    return False
                continue
            if scratch is None:
                with tempfile.NamedTemporaryFile(dir=target.parent, mode="w", encoding="utf-8", delete=False) as temp:
                    scratch = Path(temp.name)
                    temp.write(content)
            try:
                # 同目录原子发布。在 Windows 上 rename 已有目标会抛 FileExistsError。
                if os.name == "nt":
                    os.rename(scratch, target)
                else:
                    os.link(scratch, target)
            except FileExistsError:
                if same_article(target, article_url):
                    return False
                continue
            print(f"已保存 {target.name}")
            return True
        raise FileExistsError("同名文件属于其他文章，两个可用文件名均已占用。")
    finally:
        if scratch:
            scratch.unlink(missing_ok=True)


def export(entry: Entry, album: Album | None, directory: Path, reader: Reader, saved_html: Path | None) -> bool:
    prefix = f"{entry.position:03d}_" if album else ""
    if prefix and any(same_article(p, entry.url) for p in directory.glob(prefix + "*.txt")):
        return False
    if entry.paid:
        raise PermissionError("此篇标记为付费文章。")
    html, final = (saved_html.read_text(encoding="utf-8-sig"), entry.url) if saved_html else reader.read(entry.url)
    article = parse_article(html, final)
    title = one_line(article.title) or entry.title or "未命名文章"
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .")[:80].rstrip(" .") or "文章"
    if PureWindowsPath(name + ".txt").is_reserved():
        name = "_" + name
    account = one_line(article.account) or (album.account if album else "")
    position = f"{entry.position}（本次目录共 {len(album.entries)} 篇）" if album else "单篇文章"
    content = "\n".join((f"标题：{title}", f"公众号：{account or '未提供'}",
                         f"发布时间：{one_line(article.published) or entry.published or '未提供'}",
                         f"原文链接：{entry.url}", f"合集位置：{position}", "", article.text, ""))
    return write_txt(directory / f"{prefix}{name}.txt", entry.url, content)


def positive(value: str) -> int:
    if not value.isdecimal() or int(value) < 1:
        raise argparse.ArgumentTypeError("需要正整数")
    return int(value)


def main(argv=None) -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    subs = cli.add_subparsers(dest="command", required=True)
    probe = subs.add_parser("probe", help="列出文章所属合集")
    probe.add_argument("url", nargs="?")
    probe.add_argument("--html", type=Path, help="读取保存的文章 HTML")
    listing = subs.add_parser("album", help="列目录及原文链接")
    listing.add_argument("url")
    listing.add_argument("--show", type=positive)
    fetch = subs.add_parser("fetch", help="按篇导出 TXT")
    fetch.add_argument("url")
    fetch.add_argument("-o", "--output", type=Path, required=True)
    fetch.add_argument("--reverse", action="store_true", help="从目录末尾开始")
    fetch.add_argument("--limit", type=positive)
    fetch.add_argument("--keep-index", action="store_true", help="兼容参数，默认保留原序号")
    fetch.add_argument("--html", type=Path, help="单篇时读取用户保存的 HTML，原文链接写入页眉")
    args = cli.parse_args(argv)
    reader = Reader()
    try:
        if args.command == "probe" and not args.url and not args.html:
            cli.error("probe 需要文章链接或 --html 文件")
        url = public_url(args.url) if args.url else f"https://{HOST}/s"
        is_album = urlsplit(url).path.rstrip("/") == ALBUM_PATH
        if args.command == "probe":
            if is_album:
                raise ValueError("这是合集链接，可以直接用 album 查看目录。")
            body, source = (args.html.read_text(encoding="utf-8-sig"), url) if args.html else reader.read(url)
            links = discover(body, source)
            for title, address in links:
                print(f"{title}\n{address}")
            if not links:
                print("未发现所属合集，请复制微信中该合集的分享链接。")
            return 0
        if args.command == "fetch" and args.html and is_album:
            raise ValueError("--html 用于已保存的单篇文章。")
        album = read_album(url, reader) if is_album or args.command == "album" else None
        if args.command == "album":
            print(f"{album.title or '合集'}（共 {len(album.entries)} 篇）")
            for item in album.entries[:args.show]:
                print(f"{item.position:03d}  {item.title}  {item.published}\n{item.url}")
            return 0
        entries = album.entries if album else [Entry(0, url)]
        selected = (entries[::-1] if args.reverse else entries)[:args.limit]
        args.output.mkdir(exist_ok=True, parents=True)
        saved = skipped = 0
        for item in selected:
            try:
                if export(item, album, args.output, reader, args.html):
                    saved += 1
                else:
                    skipped += 1
            except ERRORS as err:
                print(f"中断于 {item.position or 1:03d} {item.title}。已保存 {saved} 篇，已存在 {skipped} 篇。{err}", file=sys.stderr)
                return 1
        print(f"已保存 {saved} 篇，已存在 {skipped} 篇，本次选择 {len(selected)} 篇。")
        return 0
    except ERRORS as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
