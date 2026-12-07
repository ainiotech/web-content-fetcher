<div align="center">

# Web Content Fetcher

**网页正文提取 · 永久免费 · 支持微信公众号**

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

</div>

---

## 简介

Web Content Fetcher 是一个轻量级的网页正文提取工具，能够自动将任意网页转换为干净的 Markdown 格式，保留标题、链接、图片和列表结构。

本版由 ainiotech 维护，在石臻说AI（shirenchuang）的网页提取工具基础上，增加了微信公众号合集目录、图片消息解析和按原序号导出 TXT。[上游项目](https://github.com/shirenchuang/web-content-fetcher)

**核心优势：**
- Scrapling 优先提取，内置 fast / stealth 双模式，自动降级
- Jina Reader 作为二级备选
- 支持微信公众号、掘金、CSDN 等国内平台；公众号需要可读取的正文
- 返回标准 Markdown 格式，便于后续处理
- 零配置，开箱即用

---

## 安装

### 使用 Skills CLI 安装增强版

```bash
npx skills add https://github.com/ainiotech/web-content-fetcher --skill web-content-fetcher
```

### 手动安装到 Claude Code

```bash
git clone https://github.com/ainiotech/web-content-fetcher.git "$HOME/.claude/skills/web-content-fetcher"
```

### 安装 Python 依赖

公众号合集和 TXT 导出只用 Python 标准库。使用通用网页转 Markdown 功能时，再安装以下依赖。

```bash
pip install scrapling html2text
```

> **注意**：在系统管理的 Python (macOS/Linux) 上，加 `--break-system-packages` 或使用 venv。

---

## 使用方式

### 公众号合集和知识库 TXT

从技能目录运行。此入口只使用 Python 标准库。

```bash
python scripts/wx_album.py probe "<文章链接>"
python scripts/wx_album.py album "<合集链接>" --show 10
python scripts/wx_album.py fetch "<合集链接>" -o "我的资料库" --reverse --limit 3
python scripts/wx_album.py fetch "<单篇文章链接>" -o "我的资料库"
```

只想看目录时用 `album`。导出时，每篇 TXT 带出处和原位置，图片在正文中标为 `[图片]`。目录中的原序号与本次选择的下载顺序独立。若 28 篇中倒序取 3 篇，文件编号为 028、027、026。碰到微信验证时，查看命令返回的中断位置和已经落盘的文件。

手上有保存的文章 HTML 时，`probe --html "文章.html"` 可以离线找合集，`fetch "<原文链接>" --html "文章.html" -o "我的资料库"` 可以离线导出。

### 在 Claude Code 中使用

直接告诉 AI 你要读取的 URL，会自动选择最佳方案：

```
帮我读取这篇文章：https://mp.weixin.qq.com/s/EwVItQH4JUsONqv_Fmi4wQ
Extract the content from https://openai.com/blog/gpt-4o
```

### 命令行单独使用

```bash
# 基础用法（自动选择 fast 或 stealth 模式）
python3 scripts/fetch.py https://sspai.com/post/73145

# 读取公众号文章，验证页会返回错误
python scripts/fetch.py https://mp.weixin.qq.com/s/xxx

# 限制输出字符数（默认 30000）
python3 scripts/fetch.py https://example.com/article 15000

# JSON 输出（含 url, mode, selector, content_length）
python3 scripts/fetch.py https://example.com --json

# 输出到文件
python3 scripts/fetch.py https://example.com/article > output.md
```

---

## 提取策略

```
URL 输入
    │
    ▼
┌─────────────────────────────────────┐
│  1. Scrapling（首选）                │
│     · fast 模式：~1-3s，大部分网站   │
│     · stealth 模式：~5-15s，JS 渲染  │
│     · 内容太少时自动 fast → stealth   │
└─────────────────────────────────────┘
    │ 失败 / 未安装依赖
    ▼
┌─────────────────────────────────────┐
│  2. Jina Reader（备选）              │
│     · 速度快（~1-2s），格式干净      │
│     · 免费额度：200次/天             │
│     · 不支持：微信公众号、部分国内站  │
└─────────────────────────────────────┘
```

### 域名路由

| 域名 | 模式 | 说明 |
|------|------|------|
| `mp.weixin.qq.com/s`、`/s/...` | fast | 优先读取文章区，验证页或缺少正文时说明原因 |
| `zhuanlan.zhihu.com` | `--stealth` | 反爬 + JS |
| `juejin.cn` | `--stealth` | JS 渲染 SPA |
| `sspai.com` | fast | 静态 HTML |
| `blog.csdn.net` | fast | 静态 HTML |
| 其他 | fast | 自动降级 |

---

## 支持平台

### 国内平台

| 平台 | 模式 | 状态 | 说明 |
|------|------|:----:|------|
| 微信公众号 (mp.weixin.qq.com) | fast | 需可读正文 | 保留文章区内的短文。验证页和仅含页脚的页面会返回错误 |
| 掘金 (juejin.cn) | stealth (auto) | ✅ | 自动降级到 stealth |
| CSDN (blog.csdn.net) | fast | ✅ | 正文精准提取 |
| 少数派 (sspai.com) | fast | ✅ | article 选择器命中 |
| 博客园 (cnblogs.com) | fast | ✅ | 文章列表和正文 |
| 知乎 (zhihu.com) | stealth | ✅ | 需有效 URL |
| 36氪 (36kr.com) | fast | ✅ | 需有效文章 URL |
| 今日头条 (toutiao.com) | stealth | ✅ | JS 渲染，需有效文章 URL |
| InfoQ 中文 (infoq.cn) | stealth (auto) | ✅ | 需有效文章 URL |
| 网易 (163.com) | fast | ✅ | 需有效文章 URL |
| 小红书 | - | ❌ | 需登录态 |

### 海外平台

| 平台 | 模式 | 状态 | 说明 |
|------|------|:----:|------|
| OpenAI Blog | fast | ✅ | article 选择器命中 |
| Google Blog | fast | ✅ | article 选择器命中 |
| Nature | fast | ✅ | 论文摘要完整 |
| arXiv | fast | ✅ | 标题/作者/摘要 |
| GitHub | fast | ✅ | README 完整提取 |
| Next.js Blog | fast | ✅ | article 选择器命中 |
| React Docs (react.dev) | fast | ✅ | 文档正文清晰 |
| MDN Web Docs | fast | ✅ | main 选择器命中 |
| Python Docs | fast | ✅ | 目录和正文 |
| Paul Graham Essays | fast | ✅ | 经典静态页 |
| 阮一峰博客 | fast | ✅ | 周刊完整提取 |
| Claude Code Docs | fast | ✅ | 文档正文 |
| Product Hunt | stealth | ⚠️ | Cloudflare 验证拦截 |
| more... | | | |

---

## 输出格式

返回标准 Markdown，自动保留：

- **标题层级**：`# ## ###`
- **超链接**：`[文字](url)`
- **图片**：`![alt](url)`（data-src 懒加载自动处理）
- **列表、代码块、引用块**

---

## 相关项目

### [Kuaifa（快发）](https://github.com/shirenchuang/kuaifa) — 公众号一键排版发布

如果你需要将 Markdown 文章发布到微信公众号，推荐使用 **Kuaifa**：

- 一键 Markdown 排版，支持多种主题
- 自动上传图片到 CDN
- 一键创建公众号草稿
- 支持预览和发布

```bash
pip install kuaifa
kuaifa publish your-article.md
```

---

## 作者

<div align="center">

**石臻说AI**

AI科技博主 · 10+年大厂AI提效专家

专注于个人提效、超级个体、AI 资讯

<img src="qrcode_for_shizhen.jpg" width="200" alt="公众号二维码"/>

*扫码关注公众号*

</div>

---

## License

本项目按 MIT 许可证发布。[完整许可文本](LICENSE)
