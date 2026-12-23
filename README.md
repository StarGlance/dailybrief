# 每日简报 · Daily Brief

说一句话，就能拿到一份**安全、快速、能离线看的单文件日报**——抖音热榜、你关注的 B 站 UP 主、RSS 订阅全在里面。点开就能用，没有任何操作门槛。

它把你要看的东西整理成一个网页文件，发到手机、存进网盘、断网都能打开。不用装 App，不用注册账号，不用懂技术。

---

## 核心卖点

### 安全 —— 放心用

- 不登录、不存 Cookie、不碰付费内容，只抓公开信息
- 所有网络请求只走 HTTPS，拒绝可疑地址；页面不加载任何外部脚本、图片或样式
- 数据只留在你自己的电脑里，不上传、不外传

### 快速 —— 不用等

- 同时抓取多个来源，图片和快照本地缓存，内容没变就不重复写
- 抓取、整理、出图全在本地完成，几步就生成一份完整日报
- 不用调用大模型、不用 API Key，不受模型快慢影响

### 方便 —— 说人话就能用

- 全程在对话里回数字、说需求，像聊天一样
- 想加关注的人、改分区、调条数、设定时，直接说一句就行
- 不用写代码、不用配环境、不用记命令

### 单文件 —— 一份文件走遍天下

- 每期只有一个 `.html` 文件，样式、脚本、数据、图片全部装在这一个文件里
- 双击就能看，发到微信、拷到手机、存进网盘都能打开
- 断网照样看，图片不丢、中文不乱码

### 零门槛 —— 谁都能上手

第一次用会弹出一个菜单，回一个数字 `1` 就行。剩下的它自己做完——你只管看结果。

---

## 使用指南

### 开始使用

1. **装技能** — 把这个仓库链接发给你的 AI 助手，说"帮我装这个技能"
2. **回 1** — 第一次会弹出菜单，回复 `1`（今日简报）
3. **拿日报** — 生成 `result/2026-12-15-第1期.html`，这就是你的日报，拷到手机就能看

想加关注的人？回复 `3`，给一个 B 站 UID 或 RSS 地址。想改条数、分区、定时？直接用话说。

### 在手机上看

把生成的 `.html` 文件发到手机（微信文件传输助手、QQ、网盘都行），用浏览器打开——封面在、中文正、点头像能看详情。不用装 App，不用联网。

### 你会拿到什么

- `result/<日期>-第N期.html` — 当天第几期日报，每期一个独立文件，永久保留
- `result/全库搜索.html` — 近 30 天全库搜索页，需要时才生成（菜单 5）

每期通常几百 KB 至约 2 MB（硬上限 4 MB）：有 Pillow 时封面和头像自动压成缩略图后内联，太大就退化成文字卡，不会撑爆文件。

### 命令（可选，普通用户用不到）

```bash
python scripts/cli.py menu                     # 首次：弹菜单
python scripts/cli.py run                      # 抓取 + 生成
python scripts/cli.py web-read --subject 123456   # 只抓某个关注
python scripts/cli.py render --latest          # 不联网，用已有数据重新生成
python scripts/cli.py check                    # 自检
```

### 测试与发布（开发者）

```bash
python -m pip install -r requirements-dev.lock
python -m pytest tests -q                      # 等价于 python tests/run_tests.py
python tools/build_manifest.py                 # 更新 manifest.json
python tools/pack.py --out ../dailybrief-8.0.0.zip --tag v8.0.0
python tools/verify_release.py ../dailybrief-8.0.0.zip --tag v8.0.0
```

### 说明

- 生成端需要 Python 3.11+，并先运行 `python -m pip install -r requirements.lock` 安装锁定依赖（v8 起使用成熟库，不再零依赖；从 v7 迁移不能在旧环境直接替换脚本）；Pillow 可选，用于压缩图片（`requirements-image.lock`）
- 抓取用的是平台公开接口，可能因风控临时失败——失败会如实标注，不影响其他来源
- `database/` 存 30 天快照与封面，`result/` 的日报永久保留
- 与 `news-summary` 二选一，不要同时启用
- MIT 许可 · 作者 StarGlance · 完整命令见 [references/manual.md](references/manual.md) · 变更见 [CHANGELOG.md](CHANGELOG.md)

---

# Daily Brief (English)

One request, and you get a **safe, fast, offline-ready single-file daily digest** — Douyin trending, your followed Bilibili creators, and RSS feeds, all in one place. Open it and go. No learning curve.

It packs everything you follow into one web page file. Send it to your phone, save it in the cloud, or open it offline — no app, no sign-up, no tech skills needed.

---

## Why Daily Brief

### Safe — use it with confidence

- No login, no cookies, no paywalled content — only public information
- HTTPS-only requests; suspicious addresses rejected; the page loads no external scripts, images or styles
- Your data stays on your own machine — never uploaded, never shared

### Fast — no waiting

- Multiple sources fetched in parallel; images and snapshots cached locally; unchanged content isn't rewritten
- Fetching, organizing and rendering all happen locally — a full digest in a few steps
- No LLM API calls, no API key — model speed never holds you back

### Easy — just talk

- Reply with numbers or plain language in chat, like a conversation
- Add follows, change zones, adjust item counts, set a schedule — just say it
- No code, no setup, no commands to memorize

### One file — take it anywhere

- Each issue is a single `.html` file with styles, scripts, data and images all inside
- Double-click to open; send it over chat, copy to your phone, drop it in the cloud
- Works offline — images intact, Chinese text renders correctly

### No learning curve — anyone can use it

The first run shows a simple menu. Reply `1`. It does the rest — you just read the result.

---

## Get Started

1. **Install** — send this repo link to your AI assistant: "install this skill"
2. **Reply 1** — the first run shows a menu; reply `1` (today's brief)
3. **Get it** — `result/2026-12-15-第1期.html` is your digest; copy it to your phone

Add a follow? Reply `3` and give a Bilibili UID or RSS URL. Want to change counts, zones or schedule? Just say it.

### On your phone

Send the `.html` file to your phone and open it in a browser — covers show, Chinese renders correctly, avatars open details. No app, no network needed.

### What you get

- `result/<date>-第N期.html` — the Nth issue of that day, one self-contained file, kept permanently
- `result/全库搜索.html` — a 30-day full-text search page, generated on demand (menu 5)

Each issue is typically a few hundred KB to about 2 MB (hard limit 4 MB): when Pillow is available, covers and avatars are resized and inlined; oversized ones fall back to text cards so the file never bloats.

### CLI (optional, not needed for regular use)

```bash
python scripts/cli.py menu                     # first run: show menu
python scripts/cli.py run                      # retrieve + render
python scripts/cli.py web-read --subject 123456   # one follow only
python scripts/cli.py render --latest          # re-render from local data, no network
python scripts/cli.py check                    # self-check
```

### Tests & release (developers)

```bash
python -m pip install -r requirements-dev.lock
python -m pytest tests -q                      # same as python tests/run_tests.py
python tools/build_manifest.py                 # refresh manifest.json
python tools/pack.py --out ../dailybrief-8.0.0.zip --tag v8.0.0
python tools/verify_release.py ../dailybrief-8.0.0.zip --tag v8.0.0
```

### Notes

- Requires Python 3.11+ and the locked dependencies (`python -m pip install -r requirements.lock`); v8 uses mature libraries instead of the standard library alone, so don't swap scripts into an existing v7 environment. Pillow is optional for image compaction (`requirements-image.lock`)
- Retrieval uses public platform endpoints and may occasionally fail under rate limiting — failures are reported honestly per source
- `database/` keeps 30 days of snapshots and covers; `result/` issues are kept permanently
- Use either DailyBrief or news-summary, not both
- MIT License · by StarGlance · full command reference in [references/manual.md](references/manual.md) · changes in [CHANGELOG.md](CHANGELOG.md)
