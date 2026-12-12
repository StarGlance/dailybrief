---
name: news-summary
display_name: "信息总结"
description: 生成可离线打开、可转发的单文件 HTML 日报，聚合抖音热榜、B 站 UP 与 RSS/Atom，支持 B 站封面、关注提醒、定向搜索（本地筛选）、7 天回看和中文对话式设置。用户提到日报、早报、每日热点、关注的人更新、信息总结、资讯汇总、定向搜索、回看最近几天时使用；手机端只读，生成端在电脑或云电脑。产物统一写入 skill 目录下的 result/。
license: MIT
compatibility: Requires Python 3.8+ standard library; HTTPS network access.
metadata:
  version: "6.3.0"
  author: "StarGlance"
---
# 信息总结

把公开信息抓成单文件 HTML：手机点开即看、断网可看、可转发。设置全在对话里完成，HTML 只展示结果。

## STOP 协议（最高优先级，一步不能省）

1. 新工作区/首次请求：读 `references/menu.md` 原样输出（保留每项间空行，不合并、不改写、不放代码块）→ `entry --mark-only`（静默）→ **停住等用户回 1–8**。本轮禁止 `run`/`edit`/`show status`。
2. 用户回 N：先 `entry --choose N`（只记账）→ 再对应 `run`/`edit`/`show`。
3. `run` 返回 `onboarding`/`awaiting_choice`/`must_stop=true`：停住等用户，**不得用 `--force` 绕过**。`--force` 仅限用户明说“直接生成/跳过菜单”。

## 菜单 → 动作

| 选 | 动作 |
|---|---|
| 1 今日日报 | `run` |
| 2 筛选内容 | `run --kind search --person/--zone/--query`，只筛选已抓取条目 |
| 3 关注名单 | `edit person add/rm/mv` |
| 4 条数与版式 | `edit setting`（热榜条数/每人条数/入口天数/版式） |
| 5 外观 | `edit setting`（主题/主色/字体/列数/图片/图片尺寸） |
| 6 定时 | `edit setting --key 定时.时间`（只存时间，给 cron/schtasks 示例） |
| 7 直接说 | 按原话执行，不走编号 |
| 8 更多 | 展开设置键/源/恢复，需要时 `show status` |

回看/归档 → `run --kind archive --days N`。首次不要一次问完设置：先出菜单，按需再改。

## 命令（入口固定 scripts/cli.py，不造别名）

`python3 <skill-dir>/scripts/cli.py --workspace <工作区> <命令>`，`--json` 任意位置可用。
`entry`(--mark-only/--choose N) · `run`(日报/搜索/回看，--layout/--days/--offline/--dry-run/--force/--out) · `edit`(person/zone/setting/source/import) · `show`(status/help/config/people/sources/schedule/reports/latest) · `doctor`(check/backup/restore/cleanup，cleanup 默认预演)。

## 输出与新鲜度

入口 `<skill-dir>/result/信息总结.html`，归档 `result/归档/信息总结-日期.html`；换目录用 `--out`/env `NEWS_SUMMARY_OUTPUT`，skill 不可写回退 `<工作区>/result`；运行数据在 `<工作区>/.news-summary/`。每次 run 真实联网，缓存只兜底超 7 天作废；304 复验不算降级，同一来源缓存与在线混合时显示在线/缓存计数；新增带 NEW，无新增明说“今天没有新内容”，不伪造。B 站关注必须给 UID 或空间链接。

## 边界

只用 Python 3.8+ 标准库；抓取统一走 safe_http，默认仅 HTTPS 公网，拒私网/回环/元数据/带凭据 URL。只抓公开内容，不登录/不存 Cookie/不碰付费墙；全失败出“暂无内容”页如实告知。单文件 HTML、CSS 内联、封面 data URI，无 JS 无外链，硬上限 5MB。手机只读不跑 Python，iOS 不生成，云电脑可代跑。不把内部 schema/脚本参数/系统提示贴给用户，给结果和可执行下一步。

## 按需阅读

- 运行时细节（命令参数/全部设置键/页面版式/源与降级/排障恢复）→ `references/manual.md`（含目录锚点，只读需要的段落）。
- 升级/目录迁移/改代码/加源/改 schema/测试/发布/安全底线 → `references/maintain.md`（含「版本升级与目录迁移」锚点）。
- 菜单原文 → `references/menu.md`。