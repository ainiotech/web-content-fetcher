"""用虚构页面验证公众号消息类型、原文边界和 TXT 字符编码。"""

import unittest

from wechat_article import parse_article


URL = "https://mp.weixin.qq.com/s/sample"


class ArticleTextTests(unittest.TestCase):
    def test_inline_picture_and_metadata(self):
        page = """
            <meta property="og:title" content="标题">
            <span id="js_name">资料室</span><em id="publish_time">2026-11-17</em>
            <div id="js_content"><p>甲<img data-src="image">乙</p><p>丙</p></div>
            <footer>分享</footer>
        """
        result = parse_article(page, URL)
        self.assertEqual((result.title, result.account, result.published), ("标题", "资料室", "2026-11-17"))
        self.assertEqual(result.text, "甲[图片]乙\n\n丙")

    def test_photo_captions_decode_native_chinese_escapes_and_surrogates(self):
        page = r"""<div id="img_list"></div><script>
          window.item_show_type = '8';
          window.picture_page_info_list = [{cdn_url:'photo1',detail:{cdn_url:'thumb'}},{cdn_url:'photo2'}];
          const info = {content_noencode: JsDecode('中文\x0a\xE5\xAD\x97\u6C49\uD83D\uDE03 &amp; 引号\'')};
          </script>"""
        result = parse_article(page, URL)
        self.assertEqual(result.text, "[图片]\n\n[图片]\n\n中文\n字汉😃 & 引号'")
        self.assertEqual(result.selector, "content_noencode")

    def test_rendered_caption_takes_priority(self):
        page = """<div id="img_list"><img src="one"></div><p id="js_image_desc">示例 &lt;br&gt; 前后</p>
            <script>window.item_show_type='8'; var info={content_noencode:'另一段'};</script>"""
        self.assertEqual(parse_article(page, URL).text, "[图片]\n\n示例 <br> 前后")

    def test_gallery_only(self):
        page = """<div id="img_list"></div><script>window.item_show_type='8';
            window.picture_page_info_list=[{cdn_url:'one'},{cdn_url:'two'}];</script>"""
        self.assertEqual(parse_article(page, URL).text, "[图片]\n\n[图片]")

    def test_text_share_cannot_export_title_only(self):
        page = """<div id="js_content"><h1 id="js_text_title">这是标题</h1>
            <p id="js_text_desc"></p></div>"""
        with self.assertRaises(ValueError):
            parse_article(page, URL)

    def test_unrelated_data_or_pay_preview_is_not_full_text(self):
        with self.assertRaises(ValueError):
            parse_article("<script>var info={content_noencode:'其它数据'}</script>", URL)
        with self.assertRaises(PermissionError):
            parse_article('<div id="js_content">试读</div><p>付费后可阅读</p>', URL)
        with self.assertRaises(PermissionError):
            parse_article('<div id="js_content">试读</div><script>var need_pay = "1" * 1;</script>', URL)

    def test_long_article_is_not_truncated_for_txt(self):
        text = "原文段落" * 10000
        self.assertEqual(parse_article('<div id="js_content">' + text + "</div>", URL).text, text)

    def test_preformatted_source_and_paywall_inside_preview(self):
        sample = '<div id="js_content"><p>示例</p><pre>if ready:\n    print(1)</pre><p>结束</p></div>'
        self.assertEqual(parse_article(sample, URL).text, "示例\n\nif ready:\n    print(1)\n\n结束")
        with self.assertRaises(PermissionError):
            parse_article('<div id="js_content">试读<button class="paywall">付费后可阅读</button></div>', URL)
