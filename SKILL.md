---
name: dailybrief
display_name: "每日社媒简报"
description: 生成可离线打开的单文件网页简报（每日社媒简报 / DailyBrief），聚合抖音热榜、B 站 UP 与 RSS/Atom；按人成块、自定义分区、NEW 角标、日期页搜索与全库关键词搜索。用户明确提到「每日社媒简报」「dailybrief」「简报」「关注的人更新」「UP 主更新」「自媒体订阅汇总」「搜索历史简报」时使用。不要用于泛泛的综合资讯简报请求（那是 news-summary 的领域）；两个技能只保留其一，迁移到 dailybrief 后请停用 news-summary。抓取数据落盘在 skill 内 database/，页面输出到 result/。
license: MIT
compatibility: Requires Python 3.8+ standard library; HTTPS network access for fetch only.
metadata:
  version: "7.0.1"
  author: "StarGlance"
---
# 每日社媒简报

把三个公开来源抓成本地数据，再离线生成网页：**每期只产出一个 HTML 文件**（样式、脚本、数据、图片全部内联，断网可看），把这个文件拷到手机即可点开。

## STOP 协议（最高优先级）

1. 开场（用户没有给出具体指令）：读 references/menu.md **原样输出**（保留空行，不合并、不改写、不放代码块）→ 运行 **python scripts/cli.py entry --mark-only**（静默）→ **停住等用户回 1–8**。本轮禁止 fetch / build / run / search --refresh；菜单原文只以 references/menu.md 为准。`--mark-only` 每次开场都会重新武装门禁（老用户同样拦截），门禁自武装起 30 分钟内有效，超时自动放行以免卡死定时任务。
2. 用户回 N：先 **entry --choose N**（只记账）→ 再执行对应动作。
3. fetch/build/run/search 返回 onboarding 或 awaiting_choice 且 must_stop=true：停住等用户，不得用 --force 绕过；--force 仅在用户明说「直接生成/跳过菜单」时用，新目录还需环境变量 DAILYBRIEF_ALLOW_FORCE=1。

## 菜单 → 动作

1 今日简报 → run（先抓后建）；2 只看网页 → build（不联网）；3 关注名单 → edit person add / rm；edit person enable / edit person disable（B 站 UID 或空间链接，RSS 必须 https）；4 自定义分区 → edit zone add / rename / rm / assign / unassign；5 调取本月数据库 → 先 list，用户明确要求全量刷新搜索页时再 search --refresh；6 定时 → edit setting set --key 定时.时间 --value HH:MM，再 show schedule 给 cron/schtasks 示例；7 直接说 → 按原话执行对应 edit/setting；8 更多 → 展开设置项：每人条数、热榜条数、保留天数、封面、未更新不显示封面。

## 命令速查

统一入口 python scripts/cli.py [--json] 命令；路径固定相对 skill 目录，--json 可放任意位置；出错输出 JSON（ok=false、code、error）并退出 2。

    entry [--mark-only | --choose N] / fetch [--dry-run] [--subject X] / build | run [--date D]
    list [--days N | --month YYYY-MM] / search --refresh [--force] / cleanup [--apply] [--result-days N]
    edit person add|rm|enable|disable ... / edit zone add|rename|rm|assign|unassign ... / edit setting set --key K --value V
    show config | people | zones | schedule | status / doctor check

## 数据与产物

- **database/**（保留 30 天）：热榜/<日期>/*.json、up主/<UID>/<日期>/*.json、rss/<feed-key>/<日期>/*.json、covers/、_state.json。
- **result/**：`<日期>-第N期.html`（当日第 N 期，N 不补零；单文件，CSS/JS/数据/图片全部内联）、`全库搜索.html`（单文件）。不再产出文件夹、images/、data.js 或「跳最新一期」页面。
- **config.json**：settings / people / zones / onboarding；加载保存均校验，坏值报错并指明字段，不静默重置。

## 页面结构

热榜（平铺，最多热榜条数）→ 关注提醒（未分类关注）→ 自定义分区（按 zones 顺序，一人可多区）。分区与人物块都是扁平分组（不套盒子，卡片是页面上唯一的盒子），人物块按关注列数换行（默认电脑 2 列、4 个 UP 成 2×2；手机恒 1 列）；块顶部真实头像或首字圆形头像、名字/来源/新鲜度与「全部 N 条」，下方默认并排 2 期小卡；同一排里只要有一张有封面，另一张就补等高的「无封面」占位，两张卡方框完全对称。新鲜度三态：与昨日基线一致「没有更新」；今日未抓取「数据截至 MM-DD · 今日未抓取」；其余「最新更新 MM-DD」；缺发布时间不显示假时间并在搜索置底；NEW=更早快照未出现（热榜不标）。页头条数与页内搜索计数按去重条目计。

交互：日期页「热榜」（电脑 3/4/5/6 默认 4；手机 1/2 默认 2）与「关注」（电脑 2/3/4/5/6 默认 2，量纲是「每行几位」；手机 1/2 默认 2，量纲是「每行几条」，人物块在手机上恒 1 列）；搜索页「结果」（电脑 2/3/4/5/6 默认 4；手机 1/2 默认 2）。控件标签与按钮效果永远同一量纲，按下即生效。偏好存 localStorage 六键（热榜/关注/搜索 × 桌面/手机），不写 config.json。点击 UP 头像/首字打开全屏详情（← 返回 / Escape，恢复焦点与滚动；**详情复用页面上同一个 .person/.cards 盒子，所以卡片宽度与 2×1 排版和页面完全一致**；最多最新 20 条并标注截断）；详情浮层锁定页面滚动并按滚动条宽度补 padding，所以开关详情不触发原页面重排，返回后位置与布局完全一致；详情卡不带 data-search、不计入搜索。控件由共享 ui.js 生成，详情 DOM 由 app.js 按内联 JSON 紧凑数据首次打开时构建并复用（无 innerHTML）；初始 HTML 只含首屏静态正文。

图片：封面与头像在构建时重编码为缩略图（封面 480×270、头像 96×96，JPEG q74）并以 data URI 内联，同一张图在 HTML 里只内联一次（重复出现只写 data-asset，由前端按名复用）；单张封面 ≤72 KB、头像 ≤18 KB，整期图片 ≤900 KB、页面 ≤4 MB，超限的封面退化为文字卡并在状态条提示。图片解码失败时卡片自动退回文字卡，所以手机 file:// 直接打开也不会出现破图。

日期页搜索框只筛当前页面；`result/全库搜索.html` 搜近 30 天、启用关注+热榜，按发布时间新到旧；搜索结果里封面占比过半才铺图位（否则整页文字卡），避免同排一图一文。真实头像抓取时尽力获取并本地保存（失败回退首字，不阻塞抓取）；搜索页结果卡有封面时展示，失效自动回退文字卡。

## 边界

- 不登录、不碰付费墙、不存 Cookie；封面头像按 sha1 存 database/covers/（页面只内联本期用到的），失败回退首字；不引入任何外部脚本、样式或图片。
- 网络只走 scripts/safe_http.py（仅 HTTPS，拒绝明文 HTTP 与私网/回环地址）。
- 改样式改 assets/template/ 后重新 build；完整已知限制见 CHANGELOG.md「已知限制」小节。

## 排障
被拦菜单：先 entry --mark-only，等用户回 1–8，再 entry --choose N。抓取失败看失败明细。样式异常跑 doctor check，改模板后重建 manifest；数据量用 list --json 或 show status。
