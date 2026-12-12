# 信息总结 · news-summary

![tests](https://github.com/StarGlance/news-summary/actions/workflows/test.yml/badge.svg)

> 把抖音热榜、B 站关注 UP 和 RSS 抓成一份**单文件 HTML 日报**：手机点开即看、断网可看、可直接转发。

最初是给自己做日报用的，现在开源出来给大家试。

**Status: stable (6.3.x)** · semver；6.x 内不破坏既有 CLI 参数，行为变化见 CHANGELOG。一个 Agent Skill，零第三方依赖，只用 Python 3.8+ 标准库。

## 我觉得还不错的几点

- **一句话就能跑**：固定 STOP 协议加固定菜单，连 0.8B 级别的本地小模型都能跟着跑完，不用强模型兜底。
- **不挑宿主**：豆包、Codex、Claude Code、DeepSeek Harness、Workbuddy 都能用；仓库里附了豆包和 OpenAI 兼容宿主的预设（`agents/`）。
- **手机也能用**：豆包手机版开云电脑工作模式，在手机里触发，云端那台执行，手机上只管看结果。
- **全平台、零依赖**：Windows / macOS / Linux 都过 CI，Python 3.8+ 只用标准库。
- **自带安全边界**：唯一网络出口只放行 HTTPS 公网地址，拒绝内网、回环和云元数据地址；不登录、不存 Cookie；产出的 HTML 无 JS。
- **原生支持 B 站和抖音**，RSS 可以填任意订阅源。

## 怎么用

不用下载、不用解压、不用敲命令。把下面这两行复制给你的 AI 助手就行：

> 帮我装这个技能，然后做今天的日报：
> https://github.com/StarGlance/news-summary

剩下的它自己来：自己下载、自己读说明、自己跑。中途会列一个 1–8 的菜单，你回一个数字，第一次选 `1`。日报生成在 `result/信息总结.html`。

### 手动运行

也可以用命令行直接跑（`--workspace` 指定工作区，首次会输出菜单）：

```bash
unzip news-summary-v6.3.0.zip
python3 news-summary/scripts/cli.py --version
python3 news-summary/scripts/cli.py --workspace ~/news run   # 首次输出菜单，回 1–8
```

产物默认写 `news-summary/result/信息总结.html`；`--out <dir>` 或环境变量 `NEWS_SUMMARY_OUTPUT` 可改。

### 三点说明

- 需要 Python 3.8+，助手会自己检查；真装不上再手动装一次。
- 纯手机本地不跑 Python；豆包手机版的云电脑模式下由云端执行，可以生成。
- B 站和抖音用的是非公开接口，可能因上游风控临时失败，失败会如实标注，不会伪造。

## 能做什么

今日日报（关注提醒/今日速览/抖音热榜/分区）· 筛选内容（只在已抓取条目中按人/分区/关键词筛选，不发起上游搜索）· 回看 1–30 天 · 关注名单（B站 UID/空间URL、RSS/Atom，按 UID/订阅URL 去重，名称仅显示）· 外观（深浅色/主色/字体/1–3列/封面开关）· 定时（只存时间并给 cron/schtasks 示例，不自动装任务）· 自检恢复（doctor check/backup/restore/cleanup）。

命令与设置键详见 `references/manual.md`；安全设计见 `SECURITY.md`。

## 输出与文件

```text
<skill>/result/信息总结.html              # 入口，永远最新
<skill>/result/归档/信息总结-日期.html     # 当日有新增才覆盖
<workspace>/.news-summary/                # 数据库/缓存/备份/日志
<workspace>/设置.json                     # 中文键，可手改
```

## 新鲜度与安全（要点）

每次运行真实联网，缓存仅失败兜底、超 7 天作废；支持 ETag/304。新条目 = 本轮没见过的 id ∪ 从未交付的 id；身份 原生ID→规范化URL→内容哈希→标题，标题变 id 不变。纯缓存（含计数无在线的 mixed）不算联网成功；`run --json` 的 `partial=true` 表示推送标记失败或部分源出错；无新增明说「今天没有新内容」。唯一网络出口 `safe_http`，默认仅 HTTPS 公网，拒私网/回环/元数据并固定已校验 IP；不登录/不存 Cookie/不读密钥；产物无 JS、无外链、CSP `default-src 'none'`。会访问 `api.bilibili.com`、`www.iesdouyin.com` 及你填的 RSS 地址，此外不发请求。

## 已知限制

- B站/抖音用非公开接口，可能因上游风控（412/429）暂失效；失败如实标注，不伪造。
- 关注上限 100；单次最多抓 30，超出本次不抓、也不自动顺延。
- B站关注必须给 UID 或空间链接，只填名称被拒。
- 同名关注按身份（UID/订阅URL）隔离；6.2.2 及更早写入的旧条目没有身份，删除/移动时若同名关注仍在，旧条目会保留到保留期结束（命令会明说）。
- 手机只读不跑 Python；iOS 不生成；无 JS（为断网/单文件的取舍）。豆包手机版需开云电脑模式，由云端那台执行。
- `result/` 是单一交付根，多工作区共享入口；多工作区用 `--out` 隔离。
- 6.2.0 及更早条目无原生 ID，靠 URL 收养；URL 也变时可能重复一次。
- Windows `schtasks` 示例未在真实 cmd.exe 验证，按需调引号。

## 环境 / 测试 / 许可

Python 3.8+ 仅标准库。这是 **Agent Skill + CLI**，不是可直接 import 的 SDK：无公开 Python API、无 PyPI 包。

```bash
python3 -m compileall -q scripts tests
python3 -m unittest discover -s tests -v
```

167 项测试，覆盖闸门/SSRF/缓存304/重试/迁移/条目与关注身份/打包隐私/发布校验/新增判定/归档/只读回退/升级状态/HTML。CI 见 `.github/workflows/test.yml`。目录与分层见 `references/maintain.md`；版本见 [CHANGELOG.md](CHANGELOG.md)（当前 6.3.0）；作者 StarGlance · MIT，见 [LICENSE](LICENSE)。

## 免责声明

仅抓取公开信息供个人阅读。不绕过登录、不抓付费内容、不存 Cookie。上游接口随时可能变更或限制，使用风险自负，请遵守各平台服务条款。

---

## English

An agent skill: Douyin hot list + Bilibili follows + RSS → one offline HTML daily brief. Python 3.8+ standard library, no third-party dependencies, no JavaScript in the output.

**Why it might be worth a try**

- **One line to run** — a strict STOP protocol and a fixed menu keep even a 0.8B local model on track.
- **Host-agnostic** — works with Doubao, Codex, Claude Code, DeepSeek Harness and Workbuddy; presets for Doubao and OpenAI-compatible hosts are bundled.
- **Works from your phone** — Doubao mobile in Cloud PC mode: the phone triggers it, the cloud machine does the work.
- **Cross-platform, zero dependencies** — Windows, macOS and Linux, all covered in CI; Python 3.8+ standard library only.
- **Safety by design** — one HTTPS-only network exit, no private addresses; no login, no cookies; the output has no JS.
- **Native Bilibili and Douyin**, plus RSS/Atom for any feed you follow.

**How to use it**

No download, no unzip, no commands. Just send these two lines to your agent:

> Install this skill and build today's brief:
> https://github.com/StarGlance/news-summary

It downloads the repo, reads the docs and runs the workflow. Reply with a number when the 1–8 menu appears (pick `1` the first time). The brief lands at `result/信息总结.html`.

**Notes**

- Python 3.8+ is required; the agent checks it, and you only install it manually if that fails.
- Phone-local Python isn't supported — use the Cloud PC inside Doubao mobile.
- Bilibili and Douyin use unofficial endpoints, so upstream rate limits can break a run. Failures are reported honestly rather than faked.

See `references/manual.md` for commands and settings, and `SECURITY.md` for the security model.
