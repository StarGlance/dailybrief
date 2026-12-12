# 信息总结 · news-summary

> 把抖音热榜、B 站关注 UP 和 RSS 抓成一份**单文件 HTML 日报**：手机点开即看、断网可看、可直接转发。

**Status: stable (6.3.x)** · semver；6.x 内不破坏既有 CLI 参数，行为变化见 CHANGELOG。一个 Agent Skill，零第三方依赖，只用 Python 3.8+ 标准库。

## 快速开始

```bash
unzip news-summary-v6.3.0.zip
python3 news-summary/scripts/cli.py --version
python3 news-summary/scripts/cli.py --workspace ~/news run   # 首次输出菜单，回 1–8
```

产物默认写 `news-summary/result/信息总结.html`；`--out <dir>` 或环境变量 `NEWS_SUMMARY_OUTPUT` 可改。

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
- 手机只读不跑 Python；iOS 不生成；无 JS（为断网/单文件的取舍）。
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

An agent skill: Douyin hot search + Bilibili + RSS → one offline HTML daily brief. Python 3.8+ stdlib, no JS.