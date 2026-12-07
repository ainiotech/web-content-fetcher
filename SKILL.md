---
name: web-content-fetcher
description: >
  Read and extract web articles as Markdown. 读取微信公众号公开文章，从文章查找所属合集，
  列出合集目录，并按原顺序编号将指定文章导出为 UTF-8 TXT。
  用于读文章、提取公众号正文、整理公众号系列或准备知识库资料。
---

# Web Content Fetcher

普通网页或单篇 Markdown 用 `scripts/fetch.py`。公众号合集、目录和知识库 TXT 用下节的 `scripts/wx_album.py`。命令中的 `<SKILL_DIR>` 是本文件所在目录。

## 公众号合集和 TXT

```bash
python "<SKILL_DIR>/scripts/wx_album.py" probe "<公众号文章链接>"
python "<SKILL_DIR>/scripts/wx_album.py" album "<合集分享链接>" --show 10
python "<SKILL_DIR>/scripts/wx_album.py" fetch "<合集分享链接>" -o "我的资料库" --reverse --limit 3
python "<SKILL_DIR>/scripts/wx_album.py" fetch "<单篇文章链接>" -o "我的资料库"
```

- 用户给了保存的 HTML 时可以离线操作。查合集用 `probe --html "文章.html"`；存 TXT 用 `fetch "<原文链接>" --html "文章.html" -o "我的资料库"`。后者把给定的出处写入页眉。
- 已有合集链接时直接列目录，用户只要目录就到此为止。手上只有文章时，`probe` 列出页面实际提供的合集。出现多个就按用户指定的系列选择；找不到时，请用户点微信里的合集标签，复制合集分享链接。
- `fetch` 每篇生成一份 TXT。页眉记录标题、公众号、发布时间、原文链接和合集位置。正文保留段落和图片位置，适合导入知识库。使用目录返回的公开原文链接，保留已有的 `chksm`。
- 优先采用微信给出的原序号，缺少完整序号时按本次目录顺序编号，再应用 `--reverse` 和 `--limit`。例如连续编号的 28 篇，倒序取末尾 3 篇，文件保留 028、027、026。作者调整合集后，跨时间对账用原文链接。
- 合集和 TXT 入口只用 Python 标准库，逐篇读取。汇报时分清目录条数、成功保存数、已存在数和中断位置。读到验证、付费或登录提示时说明实际状态，保留此前的成功文件。

## Extraction Strategy

Always try **one method per URL** — don't cascade blindly. Pick the right one upfront.

```
URL
 │
 ├─ 1. Scrapling script (preferred)
 │     Run fetch.py — check the domain routing table to decide fast vs --stealth.
 │     Works for most sites. Returns clean Markdown directly.
 │
 └─ 2. Jina Reader (fallback — only if Scrapling fails or dependencies not installed)
       web_fetch("https://r.jina.ai/<url>")
       Free tier: 200 req/day. Fast (~1-2s), good Markdown output.
       Does NOT work for: WeChat (403), some Chinese platforms.
```

### Scrapling script

```bash
python3 <SKILL_DIR>/scripts/fetch.py "<url>" [max_chars] [--stealth]
```

`<SKILL_DIR>` is the directory where this SKILL.md lives. Resolve it before calling the script.

The script has two modes built in:
- **Default (fast):** HTTP fetch, ~1-3s, works for most sites
- **`--stealth`:** Headless browser, ~5-15s, for JS-rendered or anti-scraping sites

When run without `--stealth`, the script automatically falls back to stealth if the fast result has too little content. So you rarely need to specify `--stealth` manually — the only reason to force it is when you already know the site needs it (see routing table), which saves the initial fast attempt.

## Domain Routing

Use this table to pick the right mode on the first call:

| Domain | Command | Why |
|--------|---------|-----|
| `mp.weixin.qq.com/s`、`/s/...` | `fetch.py <url>` | 读取公众号文章区，短文也直接交付；遇到验证或空壳时说明实际状态 |
| `mp.weixin.qq.com/mp/appmsgalbum` | `wx_album.py album <url>` | 列出目录和原文链接。`fetch.py <url>` 也可返回 Markdown 目录 |
| `zhuanlan.zhihu.com` | `fetch.py <url> --stealth` | Anti-scraping + JS |
| `juejin.cn` | `fetch.py <url> --stealth` | JS-rendered SPA |
| `sspai.com` | `fetch.py <url>` | Static HTML |
| `blog.csdn.net` | `fetch.py <url>` | Static HTML |
| `ruanyifeng.com` | `fetch.py <url>` | Static blog |
| `openai.com` | `fetch.py <url>` | Static HTML |
| `blog.google` | `fetch.py <url>` | Static HTML |
| Everything else | `fetch.py <url>` | Auto-fallback handles it |

## Script Options

```bash
# Basic — auto-selects fast or stealth
python3 <SKILL_DIR>/scripts/fetch.py "https://sspai.com/post/73145"

# Read a public WeChat article
python <SKILL_DIR>/scripts/fetch.py "https://mp.weixin.qq.com/s/xxx"

# Limit output to 15000 characters (default: 30000)
python3 <SKILL_DIR>/scripts/fetch.py "https://example.com/article" 15000

# JSON output with metadata (url, mode, selector, content_length)
python3 <SKILL_DIR>/scripts/fetch.py "https://example.com" --json
```

### 微信公众号正文

用户提供段落、截图或保存的文章时，直接使用所给材料。普通图文从 `#js_content` 等正文区提取。图片消息和文本分享可读取公开页面里的说明文字，并处理中文转义；图片用 `[图片]` 占位。验证页、只有标题的空壳或工具受限的页面应如实报告。

## Install Dependencies

First use only — the script checks and tells you if anything is missing:

```bash
pip install scrapling html2text
```

If on system-managed Python (macOS/Linux), add `--break-system-packages` or use a venv.

## Failure Rules

- Same URL fails once → give up, tell the user "unable to extract content from this URL"
- Do not retry — each failed call wastes context tokens
