"""使用离线页面核对公众号正文识别及现有命令行结果。"""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from scrapling.parser import Selector
import fetch


ARTICLE = "https://mp.weixin.qq.com/s/offline-example"
VERIFICATION = "<p>环境异常</p><p>当前环境异常，完成验证后即可继续访问。</p><button>去验证</button>"


class WechatArticleTests(unittest.TestCase):
    def extract(self, html, source=ARTICLE, final_url=None, limit=30000):
        page = Selector(content=html, url=final_url or source)
        return fetch.extract_content(page, source, limit)

    def test_short_body_excludes_footer_and_preserves_selector(self):
        html = '<main><div id="js_content"><p>今天只写一句。</p></div><footer>分享 收藏 在看</footer></main>'
        self.assertEqual(self.extract(html), ("今天只写一句。", "div#js_content"))

    def test_short_recognized_article_does_not_trigger_second_fetch(self):
        with patch.object(fetch, "fetch_fast", return_value=("短文", "div#js_content")), \
             patch.object(fetch, "fetch_stealth") as browser:
            self.assertEqual(fetch.fetch(ARTICLE, max_chars=2), ("短文", "div#js_content", "fast"))
            browser.assert_not_called()

    def test_actual_article_can_describe_the_verification_message(self):
        html = '<section id="js_content">' + VERIFICATION + "</section>"
        text, selected = self.extract(html)
        self.assertEqual(selected, "#js_content")
        self.assertIn("完成验证", text)

    def test_challenge_with_and_without_redirect(self):
        for html, final_url in [
            (VERIFICATION, ARTICLE),
            ('<div id="js_content">加载中</div>', "https://mp.weixin.qq.com/mp/wappoc_appmsgcaptcha"),
        ]:
            with self.subTest(final_url=final_url), self.assertRaisesRegex(PermissionError, "微信要求验证"):
                self.extract(html, final_url=final_url)

    def test_error_cli_reports_failure_without_attempting_a_second_fetch(self):
        def read_challenge(url, max_chars):
            return self.extract(VERIFICATION, source=url, limit=max_chars)

        with patch.object(fetch, "fetch_fast", side_effect=read_challenge), \
             patch.object(fetch, "fetch_stealth") as browser, \
             patch("sys.argv", ["fetch.py", ARTICLE, "--json"]), \
             redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as stopped:
            fetch.main()
        self.assertNotEqual(stopped.exception.code, 0)
        report = json.loads(out.getvalue())
        self.assertIn("微信要求验证", report["error"])
        self.assertNotIn("content", report)
        browser.assert_not_called()

    def test_long_shell_is_not_a_success(self):
        with self.assertRaisesRegex(ValueError, "没有可识别"):
            self.extract("<main>" + "赞 分享 收藏 " * 80 + "</main>")

    def test_wechat_long_link_and_alternate_article_markup(self):
        html = '<meta property="og:type" content="article"><article>正文内容。</article><footer>菜单</footer>'
        self.assertEqual(self.extract(html, source="https://mp.weixin.qq.com/s?mid=1"), ("正文内容。", "article"))

    def test_other_pages_keep_generic_extraction(self):
        html = "<body><main>" + "普通网页的主要内容。" * 30 + "</main></body>"
        for url in ("https://example.org/post?from=mp.weixin.qq.com", "https://mp.weixin.qq.com/mp/opshowpage"):
            with self.subTest(url=url):
                self.assertEqual(self.extract(html, source=url)[1], "main")

    def test_semantic_wrapper_footer_and_pay_notice(self):
        html = '<meta property="og:type" content="article"><article><p>正文</p><footer>分享 收藏</footer></article>'
        self.assertEqual(self.extract(html), ("正文", "article"))
        with self.assertRaises(PermissionError):
            self.extract('<article><div id="js_content">试读</div><p>付费后可阅读</p></article>')

    def test_lazy_image_keeps_true_source_in_place(self):
        for attrs in ("data-src='a.jpg'", 'src="pixel.gif" data-src="a.jpg"', "data-src='a.jpg' src='pixel.gif'"):
            with self.subTest(attrs=attrs):
                body = f"<p>甲<img {attrs}>乙</p>"
                self.assertEqual(fetch.html_to_markdown(body), "甲![](a.jpg)乙")
                self.assertEqual(self.extract('<div id="js_content">' + body + "</div>")[0], "甲![](a.jpg)乙")

    def test_wechat_markdown_uses_public_reader_even_if_render_flag_was_set(self):
        html = '<div id="js_content"><p>少量文字。</p></div>'
        with patch("wx_album.Reader.read", return_value=(html, ARTICLE)), patch.object(fetch, "fetch_stealth") as browser:
            self.assertEqual(fetch.fetch(ARTICLE, stealth=True), ("少量文字。", "div#js_content", "fast"))
        browser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
