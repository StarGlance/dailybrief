# 使用手册（v8.0.0）

统一入口：`python3 scripts/cli.py [--json] [--debug] <command> ...`（Windows 用 `python`，macOS/Linux 可用 `python3`）。路径固定相对 skill 目录，没有 workspace/out 参数。`--json` 可写在子命令后任意位置；退出码 `0` 成功（含部分成功与合法空结果）、`2` 参数/配置/门禁/网络策略/过期/陈旧/锁/IO 等可预期错误、`1` 仅发布校验工具使用。`check` 发现失败项时仍输出完整报告，但退出码为 `2`。`--debug`（或 `DAILYBRIEF_DEBUG=1`）才在 stderr 打印 traceback。

## 命令总表

| 命令 | 作用 | 关键参数 |
|---|---|---|
| `menu` | 门禁：输出菜单 / 武装 / 记账 | `--mark-only`、`--choose N`（1–8，0 等同 8） |
| `people` | 关注名单增删与启停 | `add --platform bilibili --uid U [--name N]`、`add --platform rss --url https://... [--name N]`、`rm/enable/disable TARGET` |
| `zones` | 自定义分区 | `add NAME [--member X]`、`rename OLD NEW`、`rm NAME`、`assign NAME --member X`、`unassign NAME --member X` |
| `settings` | 修改设置项 | `set --key K --value V` |
| `inspect` | 查看状态/配置/名单/分区/定时/数据库清单 | `--what status\|config\|people\|zones\|schedule\|list`、`--days N`、`--month YYYY-MM` |
| `web-read` | 抓取三来源并写 staging | `--dry-run`、`--subject X`（可多次）、`--stdout`、`--force` |
| `diff` | 计算 NEW/漂移与快照规划 | `--run RUN_ID` |
| `grab` | 下载并规范化封面/头像 | `--run RUN_ID`、`--limit N`、`--subject X`（身份键 / UID / 链接 / 名字）、`--force` |
| `update` | 幂等提交 staging 到 database（可断点续作） | `--run RUN_ID` |
| `render` | 生成日期页或全库搜索页 | `[--run RUN_ID] [--date D] [--latest] [--force]`；`--target search [--force]` |
| `search` | 刷新全库搜索页（兼容入口） | `--refresh`（必需）、`--force` |
| `cleanup` | 清理过期的 staging、日期数据、无引用封面与旧 result | `[--apply] [--result-days N]` |
| `check` | 自检（默认只读） | `[--probe-write]` |
| `run` | 一键今日简报：`web-read → diff → grab → update → render` | `[--date D] [--subject X] [--limit N] [--force]` |

`--subject` 接受身份键（`bilibili:123456` / `rss:host-xxxx`）、裸 UID、空间链接、RSS 地址或显示名。指定 `--subject` 时只抓指定关注、不抓热榜、不推进 `people_cursor`。

## 门禁（menu）

- `menu --mark-only`：武装门禁（`onboarding.menu_armed=true` 并清空本次选择时间）；`menu --choose N`：记录 1–8（0 等同 8）与选择时间。
- `web-read`、`grab`、日期页 `render`、`search --refresh`、`run` 默认经过门禁：未武装（first-run）或已武装但未选择均返回 `code=E_GATE` 且 `must_stop=true`，Agent 必须停住等用户回 1–8，不得自行改用 `--force`。
- 已选择且距当前不超过 30 分钟为 ready；超过 30 分钟自动放行（避免卡死定时任务），门禁历史仍保留在 onboarding 中。
- 新目录使用 `--force` 还需环境变量 `DAILYBRIEF_ALLOW_FORCE=1`；`--force` 只对应用户明确要求「直接生成 / 跳过菜单」。
- `people`、`zones`、`settings`、`inspect`、`check` 不经过门禁；`diff`、`update` 只校验 run 完整性与基线。

## 关注、分区与设置

- B 站按 UID，RSS 按规范化订阅地址（仅 https）；显示名不改身份与目录；同名不同 UID 是两个人；删关注自动移出所有分区。成员可写身份键、裸 UID、链接或显示名（重名要求改用 UID）。
- 设置项与范围：`热榜条数` 1–30（默认 10）、`每人条数` 1–5（默认 2）、`保留天数` 1–3650（默认 30）、`封面` true（默认开）、`未更新不显示封面` false（仅当日重复且 id 集与昨日相同不嵌封面）、`定时.时间` HH:MM（默认 `08:00`）。布尔值支持 true/false、1/0、开/关、是/否；规则表单一维护（`domain/config_rules.py`）。配置键名以 v7 契约夹具为准（无点号的中文键；只有 `定时.时间` 带点）。

## Staging 管线与恢复

```text
web-read ──→ staging/<run_id>/meta.json + web.json
diff     ──→ diff.json（NEW、漂移、planned snapshot / overwrite）
grab     ──→ batch.json + media/（封面/头像重编码后的规范化文件）
update   ──→ commit.json（journal）→ 提交 database/
render   ──→ result/<日期>-第N期.html（--run 时要求 run 已 committed）
```

- run_id 形如 `YYYYMMDD-HHMMSS-<8hex>`，创建时间写入 `meta.json`；staging TTL 30 分钟（从 `created_at` 起算），`diff`、首次 `grab`、`update` 过期返回 `E_RUN_EXPIRED`。
- 基线：`web-read` 记录 `config_sha256` 与 `store_baseline`；`diff` / `update` 发现配置或数据库在其后变化返回 `E_RUN_STALE`，需重新 `web-read`。
- `update` 阶段：`prepared → applying → data_committed → committed`；媒体先落盘、再快照、再 `_state.json`、再保留期清理与封面 GC。`commit.json` 记录 `planned_snapshots` / `planned_media` / `state_after` / `applied` / `error`；任意步骤崩溃后对同一 run 再次 `update --run` 会按 `applied` 续作，不重复追加；`prepared` 阶段发现基线变化同样拒绝继续（`E_RUN_STALE`）。已 `committed` 再调返回 `already_committed=true`。
- `web-read --dry-run`：只列出将抓取对象（含热榜与轮转区间），不联网、不建 run、不改配置。`web-read --stdout` 只把本次抓取的 `web.json` 打到标准输出，不创建 run、不写 staging；这两种纯读路径均不创建锁文件。`grab` 默认最多发起 300 次图片下载，`--limit` 只能在此基础上调低。
- 抓取失败语义：部分来源失败 → 退出 0 且 `partial=true`，失败明细在 `subjects` / `hot` 的 `status=error` 行；全部来源失败 → 退出 2、`code=E_FETCH_ALL`，保留 run 但不进入后续、不渲染；所有来源合法为空 → 退出 0、`empty=true`，与失败区分。
- 媒体下载不持有全局锁；`grab --limit N` 只限制本次下载数量，不推进被跳过对象的游标（游标只在 `update` 提交时按 `web-read` 记录的轮转计划前移）。

## 目录与保留

```text
database/{热榜,up主/<UID>,rss/<feed-key>}/<日期>/<NNN>.json
database/covers/<40hex>.<jpg|png|webp>、covers/_urls.json、_state.json
database/staging/<run_id>/{meta,web,diff,batch,commit}.json、media/、snapshots/
```

- 同日多次抓取：内容相同（fingerprint 一致）覆盖当天最后一份并只更新抓取时间（保留旧头像）；不同内容写下一号 `NNN.json`；日期用本地时区 `YYYY-MM-DD`。
- 保留 N 天 = 含今天最近 N 个自然日；`update` 提交时按 `retention_days` 清理超期日期目录并回收无引用封面。`result/` 默认永久保留，仅 `cleanup --result-days N` 删除过期 `<日期>-第N期.html`（不动 `全库搜索.html`）；`cleanup --apply` 成功后在同一锁内刷新搜索页，并删除过期且无未完成 journal 的 staging run。
- 备份 `config.json` 与 `database/` 即可（staging 可不备份）。

## 渲染、搜索与页面

- 每期一个文件 `result/<日期>-第N期.html`（N 为当日第几期，不补零；UTF-8 BOM）；搜索页一个文件 `result/全库搜索.html`。CSS/JS/数据/图片全部内联；CSP 为 `default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'`。
- `render --run ID` 只接受已 `committed` 的 run（未提交报 `E_USAGE`，提示先 `update`）；`render --date D` / `--latest` 只读已提交快照，不联网、不读未提交 staging、不依赖 SQLite。模板错误/缺失直接报错；页面数据 >2 MB 或整页 >4 MB 报错。
- 日期页「热榜」（桌面 3/4/5/6 默认 4；手机 1/2 默认 2）与「关注」（桌面 2/3/4/5/6 默认 2，量纲「每行几位」；手机 1/2 默认 2，量纲「每行几条」，人物块在手机上恒 1 列）；搜索页「结果」（桌面 2/3/4/5/6 默认 4；手机 1/2 默认 2）。控件由 ui.js 按唯一档位配置生成，标签与按钮效果同一量纲；偏好存 localStorage 六键 `dailybrief-cols-{hot,follow,search}-{desktop,mobile}`，不写 config.json。
- 分区与人物块是扁平分组（不套盒子，卡片是唯一的盒子），人物块按关注列数换行不折叠；顶部真实头像或首字圆形头像、名字/来源/新鲜度与「全部 N 条」，下方默认并排 2 期小卡；同排只要有一张有封面，另一张补等高「无封面」占位，两张卡方框完全对称。
- 点击头像/首字打开全屏详情：粘性栏含「← 返回」、头像、名字、来源、分区标签与条数；正文复用页面上同一个 `.person/.cards` 盒子（与页面卡片同宽、同 2×1 排版），展示最新快照条目（单关注最多最新 20 条，超出标注「共 N 条 · 显示最新 20 条」）；浮层锁定页面滚动并按滚动条宽度补 padding（`body.detail-open` + `overscroll-behavior:contain`），开关详情零重排；Escape/返回关闭并恢复焦点与滚动，Tab 焦点留在对话框内；详情卡无 `data-search`、不计入搜索；不接 history/popstate。
- 详情来自内联 JSON（`<script id="dailybrief-data" type="application/json">`）的 details 紧凑载荷（`detail-N` 按身份唯一；关注 `n/s/t/a/z/i`，条目 `i/t/s/u/r/a/p/n/c`），首次打开由 app.js 用 DOM API 构建并缓存复用；初始 HTML 只有首屏静态正文与头像按钮，无静态详情 DOM。
- 真实头像尽力获取（B 站视频响应/公开 acc/info；RSS channel image 或 Atom icon/logo），经 `https_url`/`safe_url`/安全出口与魔数校验后按 sha1 存 `database/covers/`，快照可选 `avatar_file`；失败/缺失/超预算回退首字且不报主错误；覆盖时无新头像保留旧值；GC 计入引用。页面只内联本期用到的图片：封面缩到 480×270、头像 96×96（JPEG q74，缺 Pillow 时跳过重编码只做预算），同一张图在 HTML 里只出现一次，详情卡复用页面上同名 img 的 data URI。
- 新鲜度三态：与昨日基线一致「没有更新」；今日未抓取「数据截至 MM-DD · 今日未抓取」；其余「最新更新 MM-DD」；缺发布时间不显示假时间并在搜索置底；NEW=更早快照未出现（热榜不标）。
- 全库搜索只在用户明确要求时生成（菜单 5 / `search --refresh` / `render --target search` / `cleanup --apply`）；倒序去重（新快照覆盖旧、同快照后项覆盖前项），按发布时间新到旧，上限 5000 并标注截断。搜索页与日报一样是单文件，任一字节变化即重写（JSON 输出 `changed`）；搜索页结果卡有封面时展示，失效自动回退文字卡。

## 上限与排障

- 下载侧：封面单张 1 MB、头像单张 256 KB；内联侧：封面单张 ≤72 KB、头像 ≤18 KB、单期最多 60 张封面、整期图片 ≤900 KB、整页 ≤4 MB、页面数据 ≤2 MB，超限封面退化文字卡并在状态条提示。单关注详情最多 20 条；索引 5000 条。
- 单次抓取最多 30 关注，并发 8、总预算 90 秒；头像与封面合并下载（预算 60 秒），同一 URL 命中 `database/covers/_urls.json` 缓存不再发请求。超过按名单轮转（`people_cursor` 存 `_state.json`，移除后取模，提交中断不前移）。
- 排障：被拦菜单 → 先 `menu --mark-only` 等用户回 1–8，再 `menu --choose N`；`E_RUN_STALE` → 重新 `web-read`；`E_RUN_EXPIRED` → 重新 `web-read`；`update` 中断 → 同 run 重跑 `update --run ID`；`E_BUSY` → 等另一个任务释放锁；config 报错 → 按字段修改或用 `people` / `zones` / `settings` 重做；RSS 失败 → 确认 https 地址且无 DTD；无封面 → 查封面设置/下载失败/内联预算；样式异常 → `check --json` 与 `assets/template/style.css`；manifest 不符 → `python3 tools/build_manifest.py` 重建；快照失败 → 删损坏快照后重新 `web-read` 并走完管线。skill 目录需可写；其余限制见 `CHANGELOG.md`「已知限制」。