# 信息总结 · 运行手册

运行时细节文档；入口协议见 SKILL.md，改代码/发布见 maintain.md。

## 目录
- [命令与入口状态机](#命令与入口状态机)
- [设置键与设置文件](#设置键与设置文件)
- [页面版式体积归档](#页面版式体积归档)
- [来源抓取降级](#来源抓取降级)
- [排障与恢复](#排障与恢复)

## 命令与入口状态机

`python3 <skill-dir>/scripts/cli.py --workspace <工作区> <命令>`；`--workspace` 省略用当前目录，建议显式传。`--json` 放任意位置都行（含最深层子命令后）。

- `entry --mark-only`：静默写 `onboarding.json`（awaiting_choice=true）；agent 原样输出 menu.md 后调用。
- `entry --choose N`：只记录选择、清除等待，不执行动作。
- `entry`（无参数）：打印菜单并写状态，仅留给终端用户/排障。
- `run` 未 onboarding → `status=onboarding`；等待选择 → `status=awaiting_choice`；均 `generated=false`、不建库不抓取、`must_stop=true`。
- `show help`：只打印菜单，任何工作区都不补记 onboarding。
- `run --force`：仅用户明说跳过菜单；新工作区还需环境变量 `NEWS_SUMMARY_ALLOW_FORCE=1`。
- `run --dry-run`：只打印计划，不创建状态。

```bash
run                                  # 日报
run --kind search --query 机器人      # 筛选已抓取内容（不发起上游搜索）
run --kind archive --days 7           # 回看（--days 1–30）
run --layout magazine                 # standard 封面流 / magazine 杂志流 / list 清单
run --offline                         # 只用缓存；过期也用但标“缓存”，超 7 天一律不用
run --out D:/reports                  # 换交付目录
edit person add --platform bilibili --name 示例UP主 --uid 1000001 --zone 关注
edit person add --platform rss --name 少数派 --url https://sspai.com/feed
edit person rm --name 示例UP主            # 同名多人时报错，改用 --uid/--url
edit person rm --url https://sspai.com/feed
edit person mv --uid 1000001 --zone 科技
edit zone add/rename/rm ...
edit setting set --key 外观.主色 --value "#5aa9ff"
edit source disable --name rss
edit import --v2 <旧工作区>
show status | help | config | people | sources | schedule | reports | latest
doctor check [--fix] [--deep]
doctor backup [--what db|config|all]
doctor restore [--snapshot latest|文件名] [--what db|config|all]
doctor cleanup [--apply]              # 默认只预演
```

`--limit` 0–100（搜索/回看每栏上限，0 用设置；日报分区条数由设置控制）。关注上限 100、分区 30；单次最多抓前 30 个关注，超出会明确提示“本次未覆盖”。B 站关注必须给 `--uid` 或可解析空间 URL（只填名称会被拒绝）；RSS 须 `--url`。关注身份：B 站按 UID、RSS 按订阅 URL（去跟踪参数后比较），名称只作显示——同名不同 UID/URL 是两个人，删除/移动只影响目标自己的条目（6.2.2 及更早的旧条目没有身份，同名仍在时不按名称清理并提示）；只给名称且命中多个时，`person rm/mv` 会报错并列出候选，不猜。`doctor restore` 先备份当前 DB 再替换；坏设置自动回退 last-good，不用 restore 修。

## 设置键与设置文件

设置键共 19 项，`show config` 可看当前值与默认值；键名与范围见 `assets/schema/settings.schema.json`。分组：外观（主题/主色/字体/列数/图片/图片尺寸）、内容（热榜条数/每人条数/入口天数/保留天数/归档天数/体积/标题/页脚/版式）、定时（时间/启用）、安全（允许HTTP）、源（douyin_hot/bilibili/rss）。

用户文件 `<工作区>/设置.json`（中文键可手改）。`load_config` 回退链：设置.json →（V3→V4 迁移+校验）→ `.news-summary/设置.last-good.json` → 内置默认（stderr warning）。`edit` 先校验再写，坏值不落盘；不要绕过 `edit` 直写内部英文键。旧 V3 设置自动补 `安全.允许HTTP=false`、`内容.归档天数=90`，不丢已有值。

## 页面版式体积归档

页面顺序固定五类：①关注提醒（每人 ≤2、整栏 ≤8）②今日速览（≤5）③抖音热榜（只取本地“今天”在榜 ≤10；在榜不代表结论）④分区（每区 ≤6）⑤空状态（“暂无内容”，提示换人/放宽天数/先看热榜）。来源失败不使页面失败：状态条写“部分来源不可用”，只展示已抓到内容。新增条目优先排序带 NEW 角标；本轮无新增明说“今天没有新内容”。

三种版式：standard 封面流（默认）/ magazine 杂志流 / list 清单（无封面）。封面只允许 `data:image/...;base64,...`；渲染层拒绝 http(s)、javascript: 和 >300KB 的 data URI。

体积硬上限：省流量 2MB、标准 3MB、清晰 5MB；超档位先自动清封面、再降清单版式，仍超才报错（并记录一次 ok=False 运行）。封面内部额度 900KB/1.8MB/3.2MB，按 data URI 实际字节算；不够时前面条目保留、后面退化文字卡。图片串行 + 12 秒总 deadline；单源失败只影响该封面。热榜不配图；B 站优先 i0.hdslb.com 归档图加 `@宽w_高h_1c.jpg`；RSS 只取条目级图，不用频道 logo。`外观.图片=false` 整页不请求图片。

排版与无障碍：正文 ≥14px、标题 ≥16px、meta ≥12px；≤520px 单列；触控 ≥44px；粘性导航（不支持 backdrop-filter 退实色）；支持 reduced-motion/transparency/contrast。状态条三级：提示/注意/警告。

日期排序：按 published_at 倒序；缺失时间用抓取时间兜底，不编造发布时间。日报热榜只收本地“今天”；搜索/回看按 --days 过滤；归档按本地发布日期分组、组内倒序。页面时间用本地时区。

交付：入口永远覆盖；归档只在本轮有新增时覆盖，否则保留当日最近一次有新增的版本（manifest 记 `archive_skipped=no-new-items`）。单文件不依赖归档目录其他文件，转发入口即可。输出根优先级：`--out` > `NEWS_SUMMARY_OUTPUT` > `<skill>/result` > skill 不可写时 `<工作区>/result`；`show status` 的「输出」行给出实际根与可写性。

## 来源抓取降级

| 源 | 抓什么 | 关键限制 |
|---|---|---|
| douyin_hot | 抖音公开热榜 | 免登录；不配图；真实接口只返回热词，合成 `https://www.douyin.com/search/<word>` 链接 |
| bilibili | 指定 UP 最新投稿 | 需 UID 或空间 URL；移动 UA + Referer/Origin，不带 Cookie；412/429 是上游风控，标失败不伪造 |
| rss | 用户给的 RSS/Atom | 只取条目级图；不抓全文 |

每源固定取数顺序：①fixture（仅测试，ok:false 视为失败）②宿主桥 inbox（仅 JSON 源；校验来源/subject/生成时间/有效期/条目上限，读后删除；RSS 不走）③条件请求 live（有 etag/last_modified 带 If-None-Match/If-Modified-Since；304 用缓存复验并标 revalidated，不算降级）④缓存兜底（30 分钟新鲜期，超 7 天作废）⑤失败记 errors，其他源继续。缓存键含 URL 与关键参数；B 站按 UP 独立缓存，RSS 按订阅 URL 独立缓存。mode：live/cache/stale-cache/inbox/fixture/offline/revalidated（304 复验，不算降级）/not-configured（未配置）/mixed（同一来源混合，见 mode_counts）。条目身份优先级：原生 ID（B 站 bvid、RSS guid）→ 规范化 URL（去 utm_*/spm_id_from/from/share_* 等跟踪参数、query 排序）→ 内容哈希 → 标题；标题变化不改 ID。旧行没有原生 ID 时按 URL 收养并补记原生 ID；若旧行连 URL 都变了，可能重复一次（已知限制）。新增 = 本轮之前没见过的 id ∪ 抓到但从未交付（last_pushed_at 为空）；交付成功才标记，失败下次仍算新。

并发重试：B 站/RSS 每人一任务，由 `fetch.gather_people` 统一编排，线程池 ≤6；单次运行文本抓取总预算 90 秒。只对 408/425/429/5xx 与网络异常重试（≤3 次，指数退避+抖动，Retry-After 优先）；单 UP/单订阅失败不影响其他人。预算耗尽未抓完的人数写进 freshness.skipped 与状态条，不静默。

宿主桥契约（宿主替技能抓数据写 JSON 到 `.news-summary/inbox/`）：

```json
{"schema_version":1,"producer":"宿主名","source":"bilibili","subject":"1000001","generated_at":"2026-12-02T08:00:00+08:00","expires_at":"2026-12-02T08:10:00+08:00","items":[]}
```

source 须已注册、subject 须匹配当前请求；过期/来源不符/超上限拒绝；数据只当候选输入，仍过 normalize 与运行时 schema。不能写任意路径、不能把 `../` 放进 subject；文件名由代码生成。

安全网络：唯一出口 `safe_http.get`，默认仅 HTTPS 公网；SSRF、重定向、字节上限与代理限制的完整规则见 `SECURITY.md`。`安全.允许HTTP=true` 只对明确配置的 HTTP 源生效，是降级。

## 排障与恢复

先 `show status` + `doctor check`（`--fix` 会重建运行时目录、迁移 DB 4/5/6→7 并把旧设置写回当前版本；不删除数据）；它只把本工作区自己的设置与产物算作使用痕迹（共享的 `<skill>/result` 不算），避免新工作区被误报「运行时目录被删」。

1. run 只出菜单不出页：正常闸门。按 STOP 协议走；仅用户明说跳过才 --force。
2. 设置.json 改坏：自动回退（见上）；别手删设置.json“修复”，看 warning 按键改回。
3. 页面空/只有热榜：依次查 show people（名单空？）→ show sources（源关了？）→ run --dry-run；B 站 412/429 是上游风控非配置错；RSS 是否返回 XML；--days 太窄？日报热榜只收今天。
4. 封面不显示：外观.图片 是否 true、图片尺寸、上游拒图（只影响该条）、页面只接受 data:image、体积上限自动清封面/降版式。
5. 运行被锁：FileLock 是 OS 级锁，进程退出自动释放；别手删 news.lock。先确认没有另一个 run 在跑。
6. 入口丢了/想回滚：`show latest`；备份与恢复的文件名要求见 maintain.md 的「版本升级与目录迁移」。

“没有新东西”：状态条「今天没有新内容」是如实结果；「本次未联网成功」（纯缓存 mixed 也算未联网）查网络/代理；「部分来源使用缓存」上游失败已回退；「预算内未抓完 N 人」减少关注或再跑；连续两次相同内容且 NEW 消失说明已正确标记已推送。

清理：`doctor cleanup` 预演只报告，`--apply` 真删。可清理根为“当前输出根（`--out`/env/`<skill>/result`）+ 运行时目录”，因此 `result/` 下的过期归档也会被计入。范围：超归档天数的 HTML、超 30 天封面、超 7 天抓取缓存、超 10 个 DB 备份、超 200 条运行记录。

平台：手机只读不跑 Python；iOS 不生成；工作区须可写。输出问题以 `show status` 的「输出」行为准，换位置用 `--out` 或环境变量。