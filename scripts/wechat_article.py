"""提取已取得的公开公众号页面。此模块只解析文本，不联网或执行页面脚本。"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urlsplit


@dataclass
class Article:
    title: str
    account: str
    published: str
    text: str
    selector: str
    body_html: str = ""


_VOID = set("area base br col embed hr img input link meta param source track wbr".split())
_BLOCK = set("article aside blockquote dd div dl dt figcaption figure h1 h2 h3 h4 h5 h6 hr li ol p pre section table tr ul".split())
_HIDDEN = {"script", "style", "template", "noscript"}
_FIELDS = {"activity-name", "js_name", "publish_time", "img_list", "js_image_desc", "js_text_desc", "js_text_title"}
_ORDINARY = ("div#js_content", "#js_content", "div.rich_media_content", ".rich_media_content")
_SEMANTIC = ("article", '[itemprop="articleBody"]', '[role="article"]')
_LITERAL = r"""(?:"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*')"""
_MISSING = "页面中没有可识别的公众号正文，可提供正文文字、截图或保存的文章文件。"
_ACCESS_PROMPT = re.compile(r"(?:付费|购买|支付|登录)后(?:才|方)?(?:可|能|继续)?(?:阅读|查看)(?:全文|剩余|完整)?|付费阅读全文")


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.paragraphs = []
        self.pre = False
        self.hidden = []

    def finish_paragraph(self):
        text = "".join(self.parts)
        text = text.strip("\r\n") if self.pre else text.strip()
        if text:
            self.paragraphs.append(text)
        self.parts.clear()

    def handle_starttag(self, tag, attrs):
        if tag in _HIDDEN:
            self.hidden.append(tag)
        elif not self.hidden:
            if tag == "pre":
                self.finish_paragraph()
                self.pre = True
            elif tag in _BLOCK or tag == "br":
                if self.pre:
                    self.parts.append("\n")
                else:
                    self.finish_paragraph()
            elif tag == "img":
                self.parts.append("[图片]")

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()
        elif not self.hidden and tag in _BLOCK:
            if tag == "pre" or not self.pre:
                self.finish_paragraph()
            if tag == "pre":
                self.pre = False

    def handle_data(self, data):
        if not self.hidden:
            # 排版源码中的缩进与换行，在 HTML 中属于空白。
            self.parts.append(data if self.pre else re.sub(r"[ \t\r\n\f]+", " ", data))


def plain_text(fragment: str) -> str:
    reader = _PlainText()
    reader.feed(fragment)
    reader.close()
    reader.finish_paragraph()
    return "\n\n".join(reader.paragraphs)


class _Page(HTMLParser):
    """记录候选节点的原文范围，供 TXT 和 Markdown 共用同一份正文。"""

    def __init__(self, source: str):
        super().__init__()
        self.source = source
        self.lines = [0] + [m.end() for m in re.finditer("\n", source)]
        self.stack = []
        self.fragments = {}
        self.footers = []
        self.meta = {}
        self.scripts = []
        self.album_links = []
        self.notices = []
        self.semantic_notices = []
        self.paywall = False
        self.feed(source)
        self.close()
        self.finish(0, len(source))

    def source_position(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def finish(self, index, end):
        for _, key, start in reversed(self.stack[index:]):
            if key == "footer":
                self.footers.append((start, end))
            elif key:
                parts = []
                cursor = start
                for left, right in sorted(self.footers):
                    if cursor <= left <= right <= end:
                        parts.append(self.source[cursor:left])
                        cursor = right
                parts.append(self.source[cursor:end])
                self.fragments.setdefault(key, []).append("".join(parts))
        del self.stack[index:]

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "meta":
            self.meta[attr.get("property") or attr.get("name")] = attr.get("content") or ""
        if tag in _VOID:
            return
        ident = attr.get("id")
        key = ""
        href = attr.get("href") or attr.get("data-link") or ""
        if tag == "a" and "/mp/appmsgalbum" in href and not any(k in _ORDINARY + _SEMANTIC for _, k, _ in self.stack):
            key = f"album-link-{len(self.album_links)}"
            self.album_links.append((key, href))
        elif ident == "js_content":
            key = _ORDINARY[0 if tag == "div" else 1]
        elif "rich_media_content" in (attr.get("class") or "").split():
            key = _ORDINARY[2 if tag == "div" else 3]
        elif ident in _FIELDS:
            key = ident
        elif tag == "footer":
            key = "footer"
        elif tag == "article":
            key = _SEMANTIC[0]
        elif attr.get("itemprop") == "articleBody":
            key = _SEMANTIC[1]
        elif attr.get("role") == "article":
            key = _SEMANTIC[2]
        elif re.search(r"(?:^|[\s_-])pay(?:wall|[\s_-]|$)", (ident or "") + " " + (attr.get("class") or ""), re.I):
            key = "pay-prompt"
        self.stack.append((tag, key, self.source_position() + len(self.get_starttag_text()) if key else 0))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.finish(len(self.stack) - 1, self.source_position() + len(self.get_starttag_text()))

    def handle_endtag(self, tag):
        if tag not in _VOID:
            for i in range(len(self.stack) - 1, -1, -1):
                if self.stack[i][0] == tag:
                    self.finish(i, self.source_position())
                    break

    def handle_data(self, data):
        if self.stack and self.stack[-1][0] == "script":
            # 只读取页面声明的字段，不启动 JS 运行时。
            if any(key in data for key in ("content_noencode", "item_show_type", "picture_page_info_list", "oriCreateTime", "var ct ", "window.ct ", "nickname", "msg_title", "need_pay", "is_pay_subscribe", "isPaySubscribe", "album_info_list", "appmsgalbuminfo", "var biz ", "window.biz ")):
                self.scripts.append(data)
        elif len(data.strip()) <= 160 and data.strip() and not any(tag in _HIDDEN for tag, _, _ in self.stack):
            if any(key == "pay-prompt" for _, key, _ in self.stack) and _ACCESS_PROMPT.search(data):
                self.paywall = True
            if not any(key in _ORDINARY for _, key, _ in self.stack):
                target = self.semantic_notices if any(key in _SEMANTIC for _, key, _ in self.stack) else self.notices
                target.append(data.strip())

    def field(self, key):
        return next((value for fragment in self.fragments.get(key, []) if (value := plain_text(fragment))), "")


def _decode_literal(literal: str) -> str:
    """只解 JS 字符串转义，已经是 Unicode 的中文不再按字节解码。"""
    def replace(match):
        token = match[0][1:]
        if token.startswith("x"):
            chunk = bytes.fromhex(token.replace("\\x", "").removeprefix("x"))
            try:
                return chunk.decode("utf-8")
            except UnicodeDecodeError:
                return chunk.decode("latin1")
        if token.startswith("u"):
            return chr(int(token[1:], 16))
        return {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "\n": "", "\r\n": ""}.get(token, token)

    decoded = re.sub(r"(?:\\x[0-9a-fA-F]{2})+|\\u[0-9a-fA-F]{4}|\\(?:\r\n|[\s\S])", replace, literal[1:-1])
    # 只有显式的 UTF-16 代理项需要合并，例如 \uD83D\uDE03。
    if re.search(r"[\ud800-\udfff]", decoded):
        return decoded.encode("utf-16-le", errors="surrogatepass").decode("utf-16-le", errors="replace")
    return decoded


def _script_string(scripts: str, name: str) -> str:
    match = re.search(rf"""\b(?:{name})\b["']?\s*[:=]\s*(?:JsDecode\s*\(\s*)?({_LITERAL})""", scripts)
    return _decode_literal(match[1]) if match else ""


def _array_objects(scripts: str, declaration: str):
    """逐个取出声明中数组的顶层对象，字符串中的括号不参与配对。"""
    tokens = re.compile(rf"{_LITERAL}|[\[\]{{}}]")
    for start in re.finditer(declaration + r"\s*\[", scripts):
        depth = 1
        begin = None
        for token in tokens.finditer(scripts, start.end()):
            part = token[0]
            if part in ("[", "{"):
                if depth == 1 and part == "{":
                    begin = token.start()
                depth += 1
            elif part in ("]", "}"):
                depth -= 1
                if not depth:
                    break
                if depth == 1 and begin is not None:
                    yield scripts[begin:token.end()]
                    begin = None


def album_candidates(html: str, url: str):
    """优先返回页面声明的所属合集，旧模板可回退到正文区外的合集链接。"""
    page, scripts = inspect_page(html, url)
    found = []
    for item in _array_objects(scripts, r"\b(?:window\.|var\s+)(?:album_info_list|appmsgalbuminfo)\s*="):
        found.append((_script_string(item, "title"), _script_string(item, "link"), _script_string(item, "albumId|album_id")))
    if not any(link or album_id for _, link, album_id in found):
        found = [(page.field(key), href, "") for key, href in page.album_links]
    return found, _script_string(scripts, "biz|__biz")


def inspect_page(html: str, url: str):
    """在使用页面声明或正文前检查页面级访问状态。"""
    parsed = urlsplit(url)
    verification = "微信要求验证，尚未读取到文章正文。"
    if (parsed.hostname, parsed.path.rstrip("/")) == ("mp.weixin.qq.com", "/mp/wappoc_appmsgcaptcha"):
        raise PermissionError(verification)
    page = _Page(html)
    notices = list(page.notices)
    if any(selector in page.fragments for selector in _ORDINARY):
        notices.extend(page.semantic_notices)
    notices = " ".join(notices)
    if "完成验证后即可继续访问" in notices and ("环境异常" in notices or "去验证" in notices):
        raise PermissionError(verification)
    scripts = "\n".join(page.scripts)
    paid = re.search(r"""\b(?:var\s+|window\.)(?:need_pay|is_pay_subscribe|isPaySubscribe)\s*=\s*(?:['"]1['"]|1\b|true\b)""", scripts)
    if page.paywall or paid or _ACCESS_PROMPT.search(notices):
        raise PermissionError("该页要求付费或登录，未取得公开全文。")
    if any(message in notices for message in ("访问过于频繁", "操作过于频繁", "该内容已被发布者删除", "此内容因违规无法查看")):
        raise PermissionError("该页受限或文章已不可用。")
    return page, scripts


def parse_article(html: str, url: str) -> Article:
    """返回单篇完整内容；验证、付费或无法识别的页面抛出异常。"""
    page, scripts = inspect_page(html, url)
    title = page.field("activity-name") or page.field("js_text_title") or page.meta.get("og:title") or _script_string(scripts, "msg_title")
    account = page.field("js_name") or page.meta.get("og:article:author") or page.meta.get("author") or _script_string(scripts, "nickname")
    published = page.field("publish_time") or page.meta.get("article:published_time", "")
    if not published:
        time_match = re.search(r"""\b(?:ct|ori_create_time|oriCreateTime)\s*[:=]\s*(?:JsDecode\(\s*)?['"]?(\d{10})\b""", scripts)
        if time_match:
            published = datetime.fromtimestamp(int(time_match[1]), timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S +08:00")

    def article(text, selector, body_html=""):
        return Article(title, account, published, text, selector, body_html)

    kind = _script_string(scripts, "item_show_type")
    photo = kind == "8" or (not kind and ("img_list" in page.fragments or "js_image_desc" in page.fragments))
    text_share = kind == "10" or (not kind and "js_text_desc" in page.fragments)
    if photo or text_share:
        visible = page.field("js_image_desc") or page.field("js_text_desc")
        saved_caption = "" if visible else _script_string(scripts, "content_noencode")
        content = visible or saved_caption
        selector = ("#js_image_desc" if photo else "#js_text_desc") if visible else "content_noencode"
        if saved_caption:
            # 图片/文本消息的说明本身是文本；仅将模板使用的换行标签还原。
            content = unescape(re.sub(r"<br\s*/?>", "\n", saved_caption, flags=re.I))
        if photo:
            count = page.field("img_list").count("[图片]")
            if not count:
                declaration = r"\b(?:window\.picture_page_info_list\s*=|picture_page_info_list\s*:)"
                # 图片消息的同一份清单也可能出现在另一个页面配置对象里。
                if re.search(r"\bwindow\.picture_page_info_list\s*=", scripts):
                    declaration = r"\bwindow\.picture_page_info_list\s*="
                count = sum(bool(_script_string(item, "cdn_url")) for item in _array_objects(scripts, declaration))
            if count:
                content = "\n\n".join(["[图片]"] * count + ([content] if content else []))
                if not (visible or saved_caption):
                    selector = "picture_page_info_list"
        if content.strip():
            return article(content.strip(), selector)
        raise ValueError(_MISSING)

    candidates = _ORDINARY
    if "activity-name" in page.fragments or page.meta.get("og:type") == "article":
        candidates += _SEMANTIC
    for selector in candidates:
        for fragment in page.fragments.get(selector, []):
            text = plain_text(fragment)
            if text:
                return article(text, selector, fragment)
    raise ValueError(_MISSING)
