#!/usr/bin/env python3
"""
Universal web content extractor (Scrapling + html2text).
Returns clean Markdown with headings, links, images, lists, and code blocks.

Usage:
  python3 fetch.py <url> [max_chars] [--stealth]

Modes:
  (default)   Fast HTTP fetch via Fetcher — works for most sites (~1-3s)
  --stealth   Headless rendering for JS-heavy pages (~5-15s)

Examples:
  python3 fetch.py https://sspai.com/post/73145
  python3 fetch.py https://mp.weixin.qq.com/s/xxx 30000
  python3 fetch.py https://zhuanlan.zhihu.com/p/12345 --stealth
"""

import sys
import re
import json
import logging
from urllib.parse import urlsplit


def check_dependencies(require_scrapling=True):
    """Check if required packages are installed and provide install instructions."""
    missing = []
    if require_scrapling:
        try:
            import scrapling  # noqa: F401
        except ImportError:
            missing.append("scrapling")
    try:
        import html2text  # noqa: F401
    except ImportError:
        missing.append("html2text")

    if missing:
        print(
            f"Error: missing dependencies: {', '.join(missing)}\n"
            f"Install with:\n"
            f"  pip install {' '.join(missing)}",
            file=sys.stderr,
        )
        sys.exit(1)


# CSS selectors in priority order — the first match with enough content wins.
# Covers most blog/article platforms without needing per-site customization.
CONTENT_SELECTORS = [
    "article",
    "main",
    ".post-content",
    ".entry-content",
    ".article-content",
    ".article-body",
    ".article-detail",         # 36kr
    ".article-holder",         # InfoQ
    ".post_body",              # 163.com (NetEase)
    ".markdown-body",          # GitHub
    ".Post-RichText",          # Zhihu
    "#article_content",        # CSDN
    ".article-area",           # Juejin
    ".ssa-article",            # Toutiao
    '[role="article"]',
    '[itemprop="articleBody"]',
]

# Minimum characters for a selector match to be considered "real content"
MIN_CONTENT_LENGTH = 200


def is_wechat_article(url: str) -> bool:
    """识别公众号的长短文章链接，其他微信页面仍走通用提取。"""
    parsed = urlsplit(url)
    return parsed.hostname == "mp.weixin.qq.com" and (
        parsed.path in ("/s", "/mp/appmsg/show") or parsed.path.startswith("/s/")
    )


def is_wechat_album(url: str) -> bool:
    parts = urlsplit(url)
    return parts.hostname == "mp.weixin.qq.com" and parts.path.rstrip("/") == "/mp/appmsgalbum"


def html_to_markdown(html_raw, max_chars=30000):
    """Convert raw HTML to clean Markdown."""
    import html2text

    class MarkdownReader(html2text.HTML2Text):
        def handle_starttag(self, tag, attrs):
            # 交给 HTML 解析器处理引号和实体，真实图片优先于占位 src。
            if tag == "img" and (source := dict(attrs).get("data-src")):
                attrs = [(name, value) for name, value in attrs if name not in ("src", "data-src")]
                attrs.append(("src", source))
            super().handle_starttag(tag, attrs)

    h = MarkdownReader()
    h.ignore_links = False
    h.ignore_images = False
    h.body_width = 0       # No line wrapping
    h.skip_internal_links = True
    h.ignore_emphasis = False

    md = h.handle(html_raw)
    md = re.sub(r"\n{3,}", "\n\n", md).strip()
    return md[:max_chars]


def wechat_markdown(html, url, max_chars):
    from wechat_article import parse_article

    article = parse_article(html, url)
    if article.body_html:
        markdown = html_to_markdown(article.body_html, max_chars)
        if markdown:
            return markdown, article.selector
    return article.text[:max_chars], article.selector


def extract_content(page, url, max_chars=30000):
    """
    Try content selectors to find the article body.
    Returns (markdown_text, matched_selector).
    """
    if is_wechat_article(url):
        return wechat_markdown(page.html_content, page.url or url, max_chars)

    for selector in CONTENT_SELECTORS:
        els = page.css(selector)
        if els:
            md = html_to_markdown(els[0].html_content, max_chars)
            if len(md) >= MIN_CONTENT_LENGTH:
                return md, selector

    # Fallback: convert the entire page
    md = html_to_markdown(page.html_content, max_chars)
    return md, "body(fallback)"


def _suppress_scrapling_logs():
    """Scrapling's logger is noisy (deprecation warnings, fetch info). Silence it."""
    logging.getLogger("scrapling").setLevel(logging.CRITICAL)


def fetch_fast(url, max_chars=30000, timeout=15):
    """
    Fast HTTP fetch — no JavaScript execution.
    Works for most blogs and static sites.
    """
    if is_wechat_article(url):
        from wx_album import Reader
        html, final = Reader(timeout=timeout).read(url)
        return wechat_markdown(html, final, max_chars)

    from scrapling.fetchers import Fetcher
    _suppress_scrapling_logs()

    page = Fetcher().get(url, timeout=timeout, stealthy_headers=True)
    return extract_content(page, url, max_chars)


def fetch_stealth(url, max_chars=30000, timeout=30000):
    """
    Headless browser fetch — executes JavaScript, bypasses anti-scraping.
    Used for JS-rendered pages when explicitly selected or by the general fallback.
    Slower (~5-15s) but more reliable for protected content.
    """
    from scrapling.fetchers import StealthyFetcher
    _suppress_scrapling_logs()

    page = StealthyFetcher().fetch(
        url,
        headless=True,
        network_idle=True,
        timeout=timeout,
    )
    return extract_content(page, url, max_chars)


def fetch(url, max_chars=30000, stealth=False):
    """
    Main entry point. Fetches URL and returns (markdown, selector, mode).
    If stealth=False, tries fast mode first and falls back to stealth
    when the result is too short (likely a JS-rendered page).
    """
    if is_wechat_album(url):
        from wx_album import Reader, read_album

        album = read_album(url, Reader())
        lines = [f"# {album.title or '公众号合集'}（共 {len(album.entries)} 篇）", ""]
        for item in album.entries:
            title = item.title.replace("[", r"\[").replace("]", r"\]") or "未提供标题"
            lines.append(f"{item.position:03d}  [{title}](<{item.url}>)  {item.published}".rstrip())
        return "\n\n".join(lines).strip()[:max_chars], "getalbum_resp.article_list", "album"

    if stealth and not is_wechat_article(url):
        md, selector = fetch_stealth(url, max_chars)
        return md, selector, "stealth"

    # Try fast mode first
    md, selector = fetch_fast(url, max_chars)

    # If fast mode got barely any content, the page likely needs JS rendering
    if not is_wechat_article(url) and len(md) < MIN_CONTENT_LENGTH:
        try:
            md_stealth, sel_stealth = fetch_stealth(url, max_chars)
            if len(md_stealth) > len(md):
                return md_stealth, sel_stealth, "stealth(auto-fallback)"
        except Exception:
            pass  # Stick with fast mode result

    return md, selector, "fast"


def main():
    if len(sys.argv) < 2:
        print(
            "Usage: python3 fetch.py <url> [max_chars] [--stealth]\n"
            "\n"
            "Options:\n"
            "  max_chars   Maximum output characters (default: 30000)\n"
            "  --stealth   Use headless browser for JS-rendered pages\n"
            "  --json      Output as JSON with metadata\n",
            file=sys.stderr,
        )
        sys.exit(1)

    url = sys.argv[1]
    args = sys.argv[2:]

    stealth = "--stealth" in args
    json_output = "--json" in args
    args = [a for a in args if not a.startswith("--")]
    max_chars = int(args[0]) if args else 30000

    wechat_url = is_wechat_article(url) or is_wechat_album(url)
    display_url = "https://mp.weixin.qq.com" if wechat_url else url
    try:
        if wechat_url:
            from wx_album import public_url
            url = public_url(url)
            display_url = url
        md, selector, mode = fetch(url, max_chars, stealth=stealth)

        if json_output:
            result = {
                "url": url,
                "mode": mode,
                "selector": selector,
                "content_length": len(md),
                "content": md,
            }
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(md)

    except Exception as e:
        error_msg = f"Error fetching {display_url}: {type(e).__name__}: {e}"
        if json_output:
            print(json.dumps({"url": display_url, "error": error_msg}, ensure_ascii=False))
        else:
            print(error_msg, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) < 2 or not is_wechat_album(sys.argv[1]):
        check_dependencies(require_scrapling=len(sys.argv) < 2 or not is_wechat_article(sys.argv[1]))
    main()
