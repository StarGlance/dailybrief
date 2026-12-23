# 变更记录

## 8.0.0 — 2026-12-23

正式版：由 8.0.0beta3 收敛版本号与文档；分层架构、9 份 Schema、5 份 ADR、staging/journal、冻结渲染与 beta3 的全部修复保持不变，日期页 golden HTML/DATA 两哈希仍与 v7.0.1 一致，未改动 CLI、数据格式或页面行为。

### 变更

- 所有版本号统一为 8.0.0：`VERSION`、`manifest.json`、`pyproject.toml`、`SKILL.md`、`scripts/shared/constants.py` 的 USER_AGENT、`scripts/cli.py` DESCRIPTION、`SECURITY.md` / `references/manual.md` / `references/maintain.md` / `docs/porting-invariants-v701.md`、ADR 状态与测试断言；发布包文件名去 beta 后缀（`dailybrief-8.0.0.zip`，tag `v8.0.0`）。
- README 对齐 v7.0.1 的中英双语结构、核心卖点与使用指南风格，仅按 v8 事实做最小更新：Python 3.11+ 与 `requirements.lock` 安装（Pillow 可选，`requirements-image.lock`）、v8 的 14 个顶层命令（`menu` / `web-read` / `render` / `check` / `run` 示例）、单文件产物体积口径（通常数百 KB 至约 2 MB，硬上限 4 MB），并补充开发者离线测试与发布校验命令。
- 修正 `test_time_parsing_helpers` 对 +08 时区的硬编码，改为按运行环境本地时区换算出预期日期，兼容 GitHub Actions UTC runner。
- 三份依赖锁文件（`requirements.lock` / `requirements-image.lock` / `requirements-dev.lock`）补齐 Windows 下 click 的依赖 `colorama==0.4.6`（含 PyPI 哈希与 `platform_system == "Windows"` 标记），修复 Windows 上哈希校验模式安装报错。
- 发布工具排除仓库专用 `.github/`、`.gitignore`，并像 v7 一样允许仓库根目录存在 `.git`（跳过不打包，嵌套 `.git` 仍拒绝）；与 design-notes 中「Git/CI 另行添加且不入 manifest」的约定一致。仓库根目录带 CI 配置时 `build_manifest.py`、`pack.py` 与 `verify_release.py` 仍产出与校验 141 文件的发布包。
- 本发布包不包含 `config.json`、`database/`、`result/`、日志、缓存或密钥。CLI 命令/参数/JSON 字段/错误码/退出码、config.json 与快照 schema 与 8.0.0beta3 一致。

## 8.0.0beta3 — 2026-12-22

独立审查驱动的修复版。保留 beta2 的分层、9 份 Schema、5 份 ADR、staging/journal 和冻结渲染架构；通用能力继续适配成熟库，没有为“简洁”删层，也没有引入新框架。

### 优先问题与安全修复

- **P1 热榜参考系**：diff 与 update 共用 `select_hot_reference`，当日最后快照损坏时一致回退昨日；提交前重算最终 items 指纹并与 diff 规划比对，防止 first_seen 漂移或指纹失真。用户提供的完整管线复现脚本两项断言均通过，并加入项目内集成回归。
- **P2 时间格式校验**：新增 `rfc3339-validator==0.1.4` 与实际需要的 `six==1.17.0` 传递依赖，三份锁文件均带 PyPI 哈希；Schema 适配器缺少 date-time checker 时明确报错，`check` 同步检查，不再静默接受非法时间。
- **P3 IPv6**：规范化 URL 与 HTTP Host 恢复 IPv6 字面量的 `[]`，DNS 钉扎/SNI 仍使用裸 host；修复 IPv6 重定向拼接被误判端口的问题。
- **P4 搜索回退**：优先使用索引结束日对应页面；没有对应页时复用仓储的 `newest_issue()`，按日期与整数期号选最新，不再把第 2 期字典序误选在第 10 期之后。
- **A1/A2 网络策略**：HTTPS-only 同步收紧为仅 443；跨源重定向从三个黑名单头改为安全头白名单，自定义 `X-API-Key`、Cookie、Authorization 等不得外带。连接池创建/关闭增加线程锁，容量对齐抓取并发；`Retry-After` 支持数字秒与 HTTP-date，默认 6 秒 cap 和总 deadline 保持不变。

### 次级修复与文档

- 修复空数据库日期页和搜索空态仍提示旧 `fetch` 命令的问题，统一指向 `web-read` / `run`；只有 `search.js` 的这段文案发生有意变化，其 fixed-assets 夹具同步更新，日期页 golden HTML/DATA 两哈希不变。
- `gate_epoch` 现在由 update 实际复核：首次提交与 prepared 恢复检测门禁重武装，applying 恢复仍可完成；损坏 `_state.json` 不再被 commit fail-open 当作空状态。
- 发布校验把加密 ZIP 等触发的 `RuntimeError` 转为结构化错误；快照提交校验并原样写入已哈希字节，不再 decode 后重新 dumps；当日第 1000 份快照在规划阶段明确报 999 上限，不生成随后才被路径校验拒绝的文件名。
- 图片缓存存在性使用 stat，魔数检查只读 16 字节文件头，不再为缓存命中读取整图；SKILL 图片阶段说明改为 grab 归一化、render 只读内联。
- 用户可见字符串与前端模板纳入旧命令卫生扫描；README 明确 v7（Python 3.8+、零依赖）到 v8（Python 3.11+、锁定依赖）的迁移差异，并区分技能 ZIP 本体与 HTML 产物的体积口径。
- 本轮仍是 beta：未执行正式版收敛、打 tag、push 或 GitHub Release；真机系统浏览器与微信内置浏览器验证需在物理设备上另行完成，离线测试不能替代该项。

## 8.0.0beta2 — 2026-12-22

基于 beta 实包核查的修复版；前端模板、HTML/CSS/JS 与 v7.0.1 golden 均未改动。

### 修复与加固

- 修复热榜无真实发布时间导致的内容指纹随时钟漂移：同一热榜条目沿用首次见到的时间，重复 `run` 不再错误新增快照；新增、消失和内容变化仍按原规则处理。
- `web-read`、`grab`、`run` 的全局 filelock 不再覆盖网络请求；`render`、搜索刷新与 `cleanup --apply` 也不持有全局锁执行 Pillow 解码/重编码。锁只保护配置/状态读取、基线校验、期号分配与原子提交。
- `web-read --stdout` 与正常抓取共用来源、重试和 Schema 逻辑，但不创建 run、不写 staging；它与 `--dry-run` 均为纯读路径，连 `.dailybrief.lock` 也不创建。staging meta 补齐 `gate_epoch`、`selection_mode`、`expires_at`，启用 JSON Schema 时间格式检查。
- 损坏 staging 时间戳不再 fail-open；cleanup 报告并保护无法解析的 run，且永不删除带未完成 commit journal 的 run。
- RSS/Atom 只把 defusedxml 已验证树的规范化结果交给 feedparser；B 站与抖音响应结构改为严格校验。抖音校验顶层 `active_time` 与响应时间，拒绝明显陈旧或异常未来的缓存。
- 修复 DNS/IP 钉扎时 Host 被 urllib3 写成 IP 的问题：每跳显式使用原始域名，跨域重定向重新计算并清除敏感头；真实抖音请求已验证恢复 200。重试状态收敛为 429/500/502/503/504；`grab` 默认及最大网络下载预算为 300 张，且必须先有 diff；内部错误默认不输出 traceback，仅 `--debug` 开启。
- 新目录的 `--force` 现在实际要求 `DAILYBRIEF_ALLOW_FORCE=1`，已有目录仍按用户明确指令执行；版本、UA、文档和发布工具统一为 8.0.0beta2。
- 补齐核心/图片/开发锁文件的传递依赖与包哈希；新增纯 stdout、锁作用域、门禁双确认、陈旧热榜、RSS 双解析和 journal 清理保护回归测试。

## 8.0.0beta — 2026-12-22

分层重构 beta：行为契约、固定资产、磁盘格式与 v7 7.0.1 保持一致（golden HTML/DATA 两哈希逐字节相同），CLI 重排为 14 个顶层命令；产品功能与已知限制以本节与下方 v7 历史为准。Python 运行时基线提升到 3.11+。

### 架构变化（相对 v7）

- 单一巨型脚本拆为五层：`scripts/domain/`（identity、models、config_rules、snapshot_rules、diff_rules、rotation、gate、state、errors）、`scripts/ports/`（Clock、HttpClient、Repository、Staging、MediaProcessor 协议）、`scripts/adapters/`（atomic_fs、lock_filelock、schema_jsonschema、images_pillow、json_repository、ssrf_policy、http_urllib3、retry_tenacity、feed_secure、staging_store、commit_journal、sources/{bilibili,douyin,rss}）、`scripts/presentation/`（composer、page_data、inline_media、renderer）、`scripts/usecases/`（web_read、compute_diff、grab_media、commit_update、render_issue、refresh_search、inspect_data、maintain_data、run_today）、`scripts/commands/`（14 个 Click 命令）与 `scripts/bootstrap.py`（AppContext 装配）。依赖方向单向：`commands → usecases → domain / ports ← adapters`。
- 通用能力全部适配成熟库，不再自研：click（CLI）、urllib3（唯一 HTTP 出口，手写 TLS 上下文 + DNS 钉扎 + 逐跳复验，SSRF 策略见 `adapters/ssrf_policy.py`）、tenacity（重试与 Retry-After）、feedparser + defusedxml（RSS/Atom；解析前拒 DOCTYPE/ENTITY，深度 ≤64、条数 ≤100）、filelock（跨进程写锁）、jsonschema（9 份 draft 2020-12 Schema 每次写入校验）、Pillow（可选：魔数识别与缩略图重编码）。
- 抓取与渲染分离为显式 staging 管线：`database/staging/<run_id>/`（meta.json → web.json → diff.json → batch.json + media/ → commit.json）；`update` 通过 commit journal（`prepared → applying → data_committed → committed`）幂等提交并支持每个中断点的断点续作；staging TTL 30 分钟，基线（配置 sha256 / store baseline）变化即 `E_RUN_STALE`。
- 网络与图片下载不持有全局写锁；写配置、写快照、提交在同一 filelock 锁内完成，锁超时返回 `E_BUSY`（不再误报门禁错误）。
- 发布链重写：`tools/build_manifest.py` 覆盖 tests/tools/docs/锁文件；`tools/pack.py` 白名单扫描、拒绝运行时数据/缓存/符号链接/陈旧 manifest，确定性 ZIP（固定时间戳/权限/全局排序）；`tools/verify_release.py` 校验 EOCD（拒注释与尾部数据）、CRC、重复与未规范化路径（`..`、反斜杠、盘符、绝对路径、NUL）、符号链接条目、压缩比与总量、逐文件 SHA-256 与版本/tag。

### CLI 变化（不兼容 v7 旧命令）

- 统一入口仍为 `python3 scripts/cli.py [--json] [--debug] <command>`；`--json` 可放任意位置；14 个顶层命令：`menu`、`people`、`zones`、`settings`、`inspect`、`web-read`、`diff`、`grab`、`update`、`render`、`search`、`cleanup`、`check`、`run`。v7 的 `entry` / `fetch` / `build` / `edit` / `show` / `doctor` / `list` 不再作为命令存在，分别由 `menu`、`web-read`、`render`、`people|zones|settings`、`inspect`、`check`、`inspect --what list` 取代。
- 退出码统一：成功/部分成功/合法空结果 0；全部来源失败 `E_FETCH_ALL`、参数/配置/门禁/SSRF/过期/陈旧/锁/IO 等预期错误 2 且输出结构化 JSON；发布校验失败 1；`--debug` 才在 stderr 输出 traceback。
- `run` 固定编排 `门禁 → web-read → diff → grab → update(committed) → render`，任一步失败保留 run 与证据，不渲染旧数据冒充成功；全部来源失败退出 2；部分成功 `partial=true`；空结果 `empty=true` 不与失败混淆。
- `web-read --dry-run` 零网络、零 run、零配置修改；`render --run` 不读未提交 staging；`render --date` / `--latest` 只读已提交快照且不联网、不依赖 SQLite。

### 数据与行为

- v7 行为契约、盘格式、身份/UID/URL/name 向量、`stable_id`/fingerprint、漂移矩阵、保留期边界、config/state/snapshot schema 与 v7.0.1 冻结契约一致（`tests/contract/`、`tests/fixtures/v701/`）；v7 的 283 个旧测试逐项映射到 v8 测试（`docs/behavior-matrix.md` / `.json`，由 `tests/legacy_v701/` 校验无缺口）。
- 修复与明确语义：`gate.decide` 同样拦截尚未 `menu --mark-only` 的首次使用（first-run），30 分钟 TTL 自动放行；`douyin` 适配器接受 `word_list=[]` 的合法空结果；同日重复抓取在 fingerprint 相同且显式 overwrite 时允许覆盖目标快照（断点恢复可重写），不再被 journal 的冲突保护误拒。
- 已知限制（beta）：三个数据源均为非公开接口/第三方 feed，无稳定性保证；beta 不引入 SQLite 索引，全库搜索仍走 JSON 快照扫描（5000 条上限）；沙箱环境真实 HTTPS 远端普遍 403，`tools/live_canary.py` 未在本环境实测（需显式 `--allow-network`）；不支持 gzip 响应（固定 identity）；中文目录名「热榜」「up主」沿用 v7。
- beta 包不包含 `config.json`、`database/`、`result/`、日志、缓存或密钥；未自行打 tag、push 或创建 Release。

## 7.0.1 — 2026-12-18

CI 与构建修复版；产品功能与 7.0.0 一致，CLI 命令/参数/JSON 字段/错误码/退出码、config.json 与快照 schema 均不变。

### 修复

- CI 矩阵改为显式 os × Python 配对（ubuntu-24.04 + 3.8、ubuntu-26.04 + 3.12、windows-latest + 3.8/3.12、macos-15-intel + 3.8/3.12），修复 ubuntu-latest 升至 26.04 后无 Python 3.8 构建、macOS arm64 runner 容量不足导致 job 被取消的问题。
- tools/build_manifest.py 按相对 POSIX 路径（小写优先）排序，确保 Windows/Linux/macOS 生成的 manifest.json 逐字节一致，消除 Linux/macOS 上的 manifest 漂移。
- tests/test_release.py 改用 open(..., newline='\n') 写回 manifest，兼容 Python 3.8 并保持 LF 换行。
- tests/test_docs.py 同步 CI runner 标签断言。
- tests/test_e2e.py 在重复抓取测试中固定 models.now_iso，消除抖音热榜无发布时间条目跨秒写新快照导致的偶发失败。
- 版本号升至 7.0.1（VERSION、SKILL.md、safe_http.USER_AGENT、cli.DESCRIPTION、manifest.json、tests/test_docs.py 一致）。

## 7.0.0 — 2026-12-15

正式版：安全修复（模板单遍渲染、图片魔数校验、safe_http 单请求绝对超时）、GitHub CI/仓库文件与全新中英双语 README；版本号升至 7.0.0。CLI 命令/参数/JSON 字段/错误码/退出码、config.json 与快照 schema 与 beta.10 一致。

### 新增与变更

- README 重写为中英双语：前置安全、快速、方便、单文件、零门槛卖点与使用指南，保留 CLI 速查、目录说明与 manual/CHANGELOG 引用。
- 版本号 7.0.0（VERSION、SKILL.md、safe_http.USER_AGENT、cli.DESCRIPTION 四处一致）。

## 7.0.0-beta.10 — 2026-12-15

安全修复与 GitHub CI 适配；不改前端设计与交互，CLI 命令/参数/JSON 字段/错误码/退出码、config.json 与快照 schema 不变。

### 安全修复

- 模板渲染改为单遍替换（render.py / search.py）：只替换原始模板中的占位符，标题/摘要/作者/关注名/分区名中的 `{{...}}` 原样输出，不再触发 RenderError 或把 JS/JSON 二次注入内联数据；模板内未登记占位符仍在渲染前报错。日期页与搜索页新增回归测试覆盖。
- 图片下载改为无条件按字节魔数识别（fetch.py）：不再采信服务端 Content-Type，伪装成 image/jpeg 的 HTML 等非 jpeg/png/webp 响应直接拒绝且不落盘；media.py 内联侧同样以字节魔数为准，伪装扩展名的文件退回无图。
- safe_http 单请求超时改为整次 get() 的绝对截止时间（含各地址尝试、重定向与读 body，并与共享预算 deadline 取更早者），避免慢速响应把 worker 占用到整个抓取/封面预算；新增假时钟回归测试。

### 新增与变更

- GitHub 仓库辅助文件：新增 `.github/workflows/ci.yml`（ubuntu/windows/macos × Python 3.8/3.12，校验测试、manifest 漂移、doctor、pack + verify）、`.gitignore`（排除 config.json、database/、result/ 等运行数据）、`.gitattributes`（统一 LF）；均不进入 manifest 与发布 zip。
- pack.py 的拒绝扫描允许仓库根存在 `.git`（不扫描、不打包；嵌套 .git 与 zip 内 .git 仍禁止），修复 GitHub Actions checkout 后无法打包的问题。
- 文档同步：SECURITY.md、references/maintain.md 更新单遍渲染、魔数口径、CI/git 文件与打包前清 __pycache__ 说明。
- 版本号升至 7.0.0-beta.10（VERSION、SKILL.md、safe_http.USER_AGENT、cli.DESCRIPTION 四处一致）。

## 7.0.0-beta.9 — 2026-12-15

前端重做（审美、对称、交互量纲）与菜单闸门加固；后端只改渲染输出，CLI 命令/参数/JSON 字段/错误码/退出码、config.json 与快照 schema 不变。

### 破坏性变更

- 菜单闸门：`entry --mark-only` 每次开场都重新武装（老用户同样拦截）——旧版「已有 choice 就不再武装」会让菜单形同虚设；武装后 30 分钟内未收到 1–8 才拦截，超时自动放行以免卡死定时任务。config.json 的 onboarding 新增 `awaiting_since`（缺省视为已过期，不会拦住旧配置）。
- 手机「关注」控件量纲改为「每行几条卡片」（默认 2），人物块在手机上恒 1 列；旧版「2」实际是 2 个半宽人物块、卡片被压到约 90px，标签与效果相反。

### 新增与变更

- 排版与对称：分区与人物块改为扁平分组（不再套盒子，卡片是页面上唯一的盒子），去掉「分区面板→人物面板→卡片」三层嵌套；人物块不再被拉成等高留空盒；同排只要有一张有封面，另一张补等高「无封面」占位，同一 UP 两张卡方框完全对称（旧版无封面那张会被拉出大片空白）。
- 详情：浮层锁定 body 滚动并按 clientWidth 差值补 padding（滚动条消失不重排），关闭时瞬时回滚原 scrollTop；开合前后人物块与卡片的 rect、scrollY 完全一致，焦点回到头像按钮。
- 图片：同一张图在 HTML 里只内联一次，重复出现只写 data-asset 由前端按名复用（同数据 194 KB → 177 KB）；加载失败保留 16:9 占位而不是删掉图位。
- 搜索页：封面占比过半才铺图位，否则整页文字卡，避免同排一图一文。
- 无障碍：吸顶条在没有 backdrop-filter 支持时用不透明底色（否则文字会透出来）；新增 prefers-reduced-transparency 降级、prefers-contrast 下的分段控件边框与搜索框焦点态。
- 测试/文档：test_render/test_search/test_docs/test_entry_gate 按新契约同步（新增门禁重新武装与过期放行用例），golden 哈希更新；SKILL/README/manual/design-notes/porting-invariants 同步；版本 beta.9。

## 7.0.0-beta.8 — 2026-12-15

前端重构：单文件交付、交互修正与审美重做；后端只改渲染与抓取管线，CLI 命令/参数/JSON 字段/错误码/退出码、config.json 与快照 schema 不变。

### 破坏性变更

- 交付形态：每期只产出 `result/<日期>-第N期.html`（当日第 N 期，不补零），搜索页只产出 `result/全库搜索.html`；不再产出 `<日期>-dailybrief-NNN/` 文件夹、images/、data.js 与 `result/index.html` 跳转页。
- 数据改为内联 `<script id="dailybrief-data" type="application/json">`；CSP 由「无 unsafe-inline」改为 `default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'`（单文件内联所必需，仍无任何外部来源）。
- build 不再自动刷新搜索页，只交付日报本身；搜索页在菜单 5、`search --refresh` 或 `cleanup --apply` 时生成。
- 页面内图片不再引用 images/，全部内联为 data URI（封面 480×270、头像 96×96）；超预算封面退化为文字卡。

### 新增与变更

- 单文件与体积：render.py 重写为单文件渲染（模板占位符 {{STYLE}}/{{DATA}}/{{UI_JS}}/{{APP_JS}}，输出带 UTF-8 BOM）；media.py 重写为内联规划 plan_media/inline_named（Pillow 可选重编码、单张与整期字节预算、同名去重）；页面卡片直接内联 data URI 并带 data-asset，详情载荷只传文件名、详情卡复用页面同名 img 的 src，同一张图在 HTML 里只出现一次。上限：封面单张 72 KB、头像 18 KB、单期 60 张、整期图片 900 KB、页面数据 2 MB、整页 4 MB。
- 交互修正：详情浮层复用页面上同一个 .person/.cards 盒子（与页面卡片同宽、同 2×1 排版）且不锁 body 滚动，开关详情零重排、返回后布局完全一致；跨分区同一 UP 的头像与详情指向同一个 detail-N（按身份唯一，z 字段合并全部分区）；按钮绑定统一走事件委托（data-detail-target / data-detail-close / data-layout-group），修正反向与错绑；图片解码失败降级为文字卡。
- 审美与排版：卡片同排等高（.cards align-items:stretch + .card height:100%）、封面固定 16:9、标题两行 min-height、摘要三行、meta 贴底，同一 UP 两张卡方框完全对称；粘性工具栏与详情头用 backdrop-filter；窄小圈按容器查询自动单列。
- 抓取提速：头像与封面合并为一次线程池（并发 8、预算 60 秒），URL→文件名缓存（database/covers/_urls.json）让同一 URL 二次运行不再发请求，B 站图床优先取 480w/96w 缩略图后缀；下载上限封面 1 MB、头像 256 KB。
- 搜索页：单文件 `result/全库搜索.html`，封面走 inline_named，跳转改为同目录百分号编码文件名（无 ../），新增 {{BACKLINK}}。
- 测试/文档：test_render/test_search/test_cli/test_e2e/test_golden/test_database 按单文件架构重写；golden 改为锁定单文件哈希与内联数据块哈希；SKILL/README/manual/maintain/design-notes/SECURITY/porting-invariants（新增 I17）同步；版本 beta.8。

### 兼容性说明

- 旧 result/ 里的 `<日期>-dailybrief-NNN/` 文件夹与 `result/index.html` 不再被读取，也不再被 cleanup 删除（prune_results 只删超期的单文件期号），可手动删除；database/ 与 config.json 无需迁移。
- 完整已知限制见下方唯一「已知限制」小节。

## 7.0.0-beta.7 — 2026-12-14

瘦身、提速、安全加固与解耦；不删功能/测试覆盖，不改 CLI 命令/参数/JSON 字段/错误码/退出码、config.json 与快照 schema。

### 新增与变更

- 前端共享基础合并为 ui.js（移除 layout.js）：三组六键列数控件由单一档位配置生成（空 .colswitch 占位，无 JS 隐藏），主题、reduced-motion、安全校验、highlightText、卡片构建器统一；app.js/search.js 仅写各自页面行为。
- 详情数据驱动：index.html 不再静态输出 .detail-view/.detail-card；data.js 写 details 紧凑载荷（detail-N；关注 n/s/t/a/i，条目 i/t/s/u/r/a/p/n/c；DETAIL_ITEMS_MAX=20；PAGE_DATA_MAX_BYTES=4 MB），app.js 首次打开用 DOM API 构建并缓存复用，保留 ARIA/焦点环/Escape/返回/滚动恢复/无 history 语义，详情卡不计入搜索计数。20×20 夹具 index.html+data.js 由 203,331 B 降至约 111 KB（约 55%）。
- 安全：safe_http 删除 allow_http/_PinnedHTTPConnection/明文 HTTP 分支（HTTPS-only、80/443、公网与混合 DNS 校验、DNS 钉扎、逐跳复验、上限/deadline 保留）；models.https_url 统一外部图片 HTTPS 升级与 safe_url；渲染临时目录用 mkdtemp；前端禁 innerHTML/eval/定时器/网络 API，外链仅 http(s)、图片仅相对路径；pack 拒绝扫描保留。
- 性能与解耦：search 倒序去重且仅对获胜 id 构造 Item/payload，覆盖与同时间顺序不变；database 单次读取旧快照/共享来源遍历/history_keys 读原始字典；fetch 统一 _download_image/_download_batch 与 _selection；config 规则表与 people_by_identity/resolve_person_any；compose 提供 iter_ordered_blocks/view_items(include_detail=True)；doctor 复用 avatar_file_of；atomic_write_text 委托字节写。新增 commands.py（命令实现）、cli_text.py（纯文本）、media.py（媒体预算），cli.py 瘦身为薄入口，render.fill_template/json_for_script 供 search 复用。
- 测试/文档/清理：support.py 增 make_item 与快照种子，test_hygiene 只计生产引用，新增安全、数据库单次读取/原始历史、搜索去重/同刻顺序、媒体批处理、页面守卫/转义/20×20 夹具、pack 拒绝 .git/pycache 等回归；版本 beta.7；manifest 生产文件 35→38（+commands.py/cli_text.py/media.py，layout.js→ui.js）；删除 .github/、.gitattributes、.gitignore 与 CI 专属测试；各处文档与 I3/I9/I11/I15/I16 同步。

### 破坏性变更

- 无；旧数据无需迁移。完整已知限制见下方唯一「已知限制」小节，beta.7 未新增条目。

## 7.0.0-beta.6 — 2026-12-14

交互列布局、多层嵌套卡片、真实头像本地保存与关注全屏详情界面。

### 新增

- 三组独立交互列数控制：日期页粘性工具栏「热榜」（电脑 3/4/5/6、默认 4；手机 1/2、默认 2）与「关注」（UP 小圈：电脑 2/3/4/5/6、默认 2；手机 1/2、默认 2）；全库搜索页独立「结果」控件（电脑 2/3/4/5/6、默认 4；手机 1/2、默认 2）。偏好存 localStorage 六键（热榜/关注/搜索 × 桌面/手机），搜索与关注互不影响，桌面与手机互不覆盖。
- 新增 assets/template/layout.js（纯 ES5、零依赖、无网络、无定时器）：原生 click 同步提交档位，只通过 data-hot-cols / data-follow-cols / data-search-cols / data-layout-max 驱动 CSS 变量与页面最大宽度；搜索页只读写 search 组，日期页不残留 search 属性。
- 多层嵌套圆角卡：分区大圈（.sec-zone）→ UP 小圈（.person，圆角外卡含头像/名字/来源/新鲜度/「全部 N 条」）→ 两期视频小卡（.cards > .card；桌面并排 2 列，手机关注=2 或小圈容器 ≤320px 时自动单列堆叠）。
- 真实 UP 头像本地保存：B 站视频响应/公开资料接口尽力取头像，RSS 取 channel image 或 Atom icon/logo；经 safe_http 公网校验、https 升级、图片魔数校验与单张 512 KB 上限后按 sha1 存入 database/covers/，快照顶层可选 avatar_file，GC 引用保护头像；失败、缺失或无头像回退「首字圆形头像」，不阻塞抓取与快照写入。
- 关注详情界面：点击 UP 头像（含首字回退按钮）打开同页面独立全屏覆盖层（role=dialog / aria-modal），顶部粘性栏含「← 返回」、头像、名字、来源与条数，按当前「关注」列数排网格展示最新快照条目（单关注防御上限 20 条，超出标注「共 N 条 · 显示最新 20 条」）；Escape/返回关闭、背景滚动锁定与惰性、Tab 焦点约束、关闭恢复触发头像焦点与原滚动位置；详情卡不带 data-search，不参与页内搜索/计数。
- 布局与视觉：热榜/关注/搜索 5 列对照桌面参考图、默认关注 2 列形成 2×2、UP 内两期并排对照 UP 参考图、手机 2 列对照手机参考图；封面 16:9、标题摘要 2 行截断、底部元信息沉底；工具栏与详情头栏为半透明功能层（@supports 渐进启用，默认实色回退），内容卡片与详情正文保持实色；支持 prefers-reduced-motion（保留颜色/按压反馈、去掉位移缩放与淡入，滚动 behavior:auto）、prefers-reduced-transparency（实色）、prefers-contrast: more（增强边框与激活态对比）；只借鉴实用设计核心逻辑，不引入外部库、手势、spring、声音触觉或固定布局限制。
- 全库搜索页结果卡支持已索引封面（沿用日期页封面/标题/底部元信息样式），旧封面路径失效时 error 事件隐藏封面退回纯文字卡；搜索页输出纳入 layout.js（五文件逐字节比较与原子发布）。
- 关注小圈提示固定显示「全部 N 条」；详情额外条目的封面按首屏优先纳入现有 60 张/12 MB 预算与复制，超限仍退化文字卡。

### 变更

- 版本升至 7.0.0-beta.6（VERSION、SKILL.md、safe_http.USER_AGENT、cli.DESCRIPTION 四处一致）；manifest 生产文件 34→35（新增 assets/template/layout.js），发布 zip 条目 67→68。
- 文档同步：README / SKILL / manual 说明三组控件、档位与六键记忆、嵌套卡片、头像回退与详情界面；maintain / design-notes / docs/porting-invariants（新增 I15）更新产物清单、模板变量、不变量与设计取舍；SECURITY 补充头像下载与本地存储边界。
- 页面渲染：卡片 body 改为标题→摘要→底部元信息纵向排列，meta 使用 tabular-nums；分区标题与 UP 小圈统一使用 .sec-zone / .blockgrid 结构；搜索页只应用 --search-cols，不复用关注列数。

### 破坏性变更

- 无。旧快照无 avatar_file 时按为空兼容，旧 config.json 无需迁移；浏览器新增的六键与详情状态仅存本地，不写入 config.json 或数据库。

### 兼容性说明

- 完整已知限制统一见下方唯一的「已知限制」小节（beta.6 已补充 B 站头像接口与单期头像预算条目）。

## 7.0.0-beta.5 — 2026-12-14

最终小修清单（仅本轮六条）：

- 不可见字符剥离：scripts/models.py 的 clean_text 在去标签后剔除双向控制与零宽字符（U+200B–U+200F、U+202A–U+202E、U+2066–U+2069、U+FEFF），标题/摘要/作者/分区名统一生效；SECURITY.md 同步说明。
- 中文目录名风险披露（不改名）：database/ 目录名仍为「热榜」「up主」；CHANGELOG 已知限制与 README 说明需在支持 UTF-8 文件名的环境解包/迁移，不认 UTF-8 文件名的解压工具会导致数据库无法识别。
- .tmp-search-* 崩溃残留清扫：write_search_page 在恢复 .search-prev 后清理 result 同目录下所有 .tmp-search-* 临时条目，避免上次发布崩溃留下的垃圾目录。
- golden 重生成机制：tests/test_golden.py 支持 DAILYBRIEF_UPDATE_GOLDEN=1 运行后重算并写回 GOLDEN_SHA256 / GOLDEN_DATA_JS（LF、精确正则、打印新哈希）；references/maintain.md 补充使用说明。
- CLI 错误码字段：两处顶层错误 JSON 增加 code（E_GATE / E_CONFIG / E_ENTRY / E_RENDER / E_SEARCH / E_DB / E_PATH / E_FETCH；TimeError→E_DB、OSError→E_PATH；兜底 E_INTERNAL），原 ok/error 文本、文本输出与退出码不变。
- Python 3.8 手改快照时间说明：已知限制建议 published_at 使用 +08:00 偏移形式；Python 3.8 的 datetime.fromisoformat 原生不认 Z，本项目 parse_iso_strict 会先把末尾 Z 归一化为 +00:00 后再解析，统一显式偏移更稳。

## 7.0.0-beta.4 — 2026-12-14

beta.3 深挖报告收口：发布门完整性、新鲜度三态、时间诚实性与搜索/清理一致性。

### 修复

- verify_release 增加 EOCD 结构校验：拒绝非空 zip 注释与 EOCD 之后的任何尾部字节；archive.read 捕获 zlib.error / EOFError，坏压缩流转为结构化 problem 而非裸 traceback；新增可选 --sha256 锚定整包哈希。
- 新鲜度改为三态：当日重复快照（id 集与昨日相同）为「没有更新」；今日未抓取为「数据截至 MM-DD · 今日未抓取」；其余为「最新更新 MM-DD」。未抓取块 stale=False、不隐藏封面；状态条改为「部分关注今日未抓取」。
- 只有抖音热榜继续用 seen-at 作为发布时间；B 站 / RSS 缺失或无法解析时间时保留空串，不再伪造当前时间，页面不显示假时间，页面与搜索排序均置底；doctor 只校验非空 published_at。
- B 站 bvid URL 回退经过 safe_url，非法/控制字符 bvid 得到空 URL。
- 搜索页发布改为备份切换：旧 search/ 先 rename 到 .search-prev，临时目录再 rename 到 search/，失败回滚；write_search_page 开头恢复崩溃遗留备份，消除旧目录先删导致的消失窗口。
- cleanup --apply 成功后在同一把单写者锁内刷新全库搜索页；带 --result-days 时同时刷新 result/index.html，避免删除旧期后索引与跳转页死链；dry-run 不刷新。
- search --refresh 纳入首次菜单门禁（新增 --force），entry 的 forbidden 列表加入 search；修复菜单第 5 项对应命令可绕过门禁的问题。
- 删除仅被测试引用的 config.unclassified 死代码。

### 变更

- 解析缓存补齐 fetch：referenced_covers / gc_covers / prune 接受并透传显式 cache；run_fetch 接受可选 cache；cli run 用同一 cache 依次执行 fetch 与 build，使 GC 与 build/search 共享解析结果。
- 版本升至 7.0.0-beta.4（VERSION、SKILL.md、safe_http.USER_AGENT、cli.DESCRIPTION 四处一致）；SKILL / manual / maintain / design-notes / docs/porting-invariants 同步三态、缺失时间、门禁、清理刷新、发布校验与缓存口径。

## 7.0.0-beta.3 — 2026-12-14

发布链回填、安全加固、健壮性修复与口径统一的收口版本，落地 beta.2 审查台账的全部 P0 与 P1，并纳入低成本 P2。

### 新增

- 发布包补齐开发资产：zip = manifest 列出的 34 个生产文件 + manifest.json + tests/ + tools/ + docs/ 下全部普通文件（仍是确定性 zip）；verify_release 对扩展路径做前缀白名单和禁止文件扫描。extras 不被 manifest 逐文件哈希覆盖，已在 references/maintain.md 注明。
- docs/review-response-7.0.0-beta.2.md（两轮审查台账归档）与 docs/porting-invariants.md（移植不变量 I1–I12，逐条挂测试）随包发布。
- `fetch --subject`：只抓指定关注（身份键、裸 UID/空间链接或显示名，可重复），不抓热榜、不参与轮转、不改写 `people_cursor`。
- 关注数超过单次上限（200 以内、30 以上）改为按名单环形轮转：游标存 `database/_state.json`，每次抓 30 位，下次从上次断点继续；`summary.errors` 写明本次区间与下次起点，文本输出可见；`edit person add` 超过上限时返回 notice。
- 进程内快照解析缓存：同一次 build 中 render 与 search 共享 `(path, mtime_ns, size)` 缓存，每个快照至多解析 1 次。
- 回归测试补充：RSS 9KB 注释绕过 DTD、坏时间戳、FetchError 不重试、304、prune/gc 失败、轮转与 --subject、CSP/data.js、去重计数、带空格路径定时、缓存命中与失效、文档一致性等。

### 变更

- 版本升至 7.0.0-beta.3（VERSION、SKILL.md、safe_http.USER_AGENT、cli.DESCRIPTION 四处一致）；README 删除硬编码版本改为「见 VERSION」。
- SKILL.md 删除内嵌菜单副本，只保留「读 references/menu.md 原样输出」指令；doctor 的 menu 检查升级为结构校验（存在 + 8 个编号项 + 「回数字继续」）。
- 菜单「回 0」与 choose(0) 对齐：0 归一化为 8（展开全部），菜单原文不变；菜单第 5 项措辞改为「全量刷新搜索页」。
- 搜索页内容比较：index.html、data.js、style.css、search.js 四个文件逐字节相同才跳过重写，任一变化（含模板变更）重新发布。
- 页面安全收紧：日期页与搜索页 CSP 去掉 script-src/style-src 的 unsafe-inline；日期页内联数据脚本改为同目录 data.js（window.__DAILYBRIEF_PAGE__）；result/index.html 跳转页仍保留内联样式与脚本，不在本次范围。
- 条数口径统一：页头与「新增 N」按去重条目计；日期页 article/hotitem 增加 data-id，app.js 用 ES5 对象去重计数，同一人出现在多个分区不重复计数。
- 错误文案与可见性：safe_http 去掉不存在的「安全.允许HTTP」开关提示；fetch 错误信息不再固定截断 200/120 字符（去换行、超 500 才截断）；cli 文本输出展示不属于具体对象的全局错误。
- 性能表述更准确：一次 build 只扫一次目录；解析次数经进程内缓存后每个快照至多 1 次。
- 已知限制合并为下方唯一的「已知限制」清单；SKILL/manual/README 只留核心边界与指针。design-notes 增补 gzip（identity）取舍与热榜链接语义。
- 隐私与计费常量口径：limits.py 改为如实描述（网络策略常量仍归 safe_http.py），保留期上下界收口为 RETENTION_MIN / RETENTION_MAX。
- SKILL 速查补 `edit person enable/disable`；带空格安装路径的 cron 示例自动加 shlex 引号并给出 schtasks 告警；list 文本按平台给出 python/python3 提示。
- agents/doubao.yaml 与 openai.yaml 保持同源并加注释，test_docs 断言两份一致。

### 修复

- RSS 校验不再只看前 8KB：解析前对全文大小写无关拒绝 DOCTYPE/ENTITY，解析后仍限嵌套深度 64，单源最多 100 条、响应上限 2MB；SECURITY.md 同步。
- 坏 published_at 不再导致搜索页崩溃：统一 safe_timestamp（非法时间记 0 排最后）；cli 捕获 TimeError/OSError，并对未知异常输出结构化错误（JSON ok=false 或文本「内部错误：类型：消息」，退出码 2；DAILYBRIEF_DEBUG=1 打印 traceback）。
- with_retry 对 FetchError 立即抛出，不再把非法 JSON/结构错误重试 3 次；429/5xx 重试策略不变。
- 304 不再被当作空成功响应：抛不可重试的 HttpStatusError(304)。
- prune / prune_results 先删除成功才计入 removed，失败进入 failed 列表；gc_covers 通过可选 failures 汇报 unlink 失败；cli cleanup 文本提示删除失败项。
- entry 的 --choose / --mark-only 写入 config 时与 edit 共用同一把单写者锁。
- Item.from_dict 读取 url 时走 safe_url，javascript:/data: 等非 http(s) 链接丢弃为空串。
- hdslb.com 封面 Referer 规则下沉到 sources/bilibili.py 的 cover_headers；compose 文档字符串与 paths.py 的函数内 import 清理。

### 破坏性变更

- 无。旧快照与旧 config.json 无需迁移；搜索页 index 输出新增 changed 字段（附加字段）。

### 已知限制

- 订阅地址仅支持 https（沿用 safe_http 的 HTTPS 默认策略）。
- 抖音热榜接口只返回词条，热榜条目链接为抖音搜索页，不是原视频链接。
- B 站 UP 接口为公开非官方地址，无签名与凭据；对方调整风控或签名时该来源可能失效。
- B 站 UP 头像沿用公开非官方资料接口（acc/info，无 WBI 签名与凭据），可能受风控或字段变化影响；头像请求、下载、魔数校验失败时页面回退首字圆形头像，不阻塞视频抓取与快照写入。RSS 头像仅在订阅源提供 channel image 或 Atom icon/logo 时使用（beta.6）。
- 头像下载单张上限 256 KB、内联单张 ≤18 KB（重编码为 96×96），与封面预算分开计算；超限、缺失或旧快照无 avatar_file 时回退首字圆形头像；头像与封面同存 database/covers/，由快照引用 GC 一并保护（beta.6，beta.8 改为内联预算）。
- 单次抓取最多 30 个关注，超出按名单环形轮转（游标存 database/_state.json），多次运行覆盖全部关注；已移除关注后游标按新长度取模；若抓取在写状态前中断，游标不前移。
- 全库搜索索引上限 5000 条，超出会在搜索页标注，不静默丢弃。
- 单期封面上限 60 张；下载单张上限 1 MB，内联单张 ≤72 KB（重编码为 480×270 JPEG q74）、整期图片合计 ≤900 KB、整页 ≤4 MB、页面数据 ≤2 MB，超限退化为文字卡并在状态条提示（beta.8 单文件内联预算）。
- 抓取不启用 gzip（Accept-Encoding: identity，安全取舍与重审条件见 references/design-notes.md）。
- skill 目录需可写：运行数据在 skill 内（config.json、database/、result/），只读安装位置不可用；暂不支持通过环境变量迁出。
- 首次使用强制菜单门禁（回 0 等同回 8 展开全部）。
- 定时任务只给示例命令，不自动安装；Windows schtasks 示例未在真实任务计划服务实测，含空格路径需按输出提示手工调整。
- 不登录、不存 Cookie；不迁移 6.3.0 SQLite 数据（关注、分区与设置需重新配置）。
- 不再产出 result/index.html 跳转页与 images/ 目录：每期只有一个 `result/<日期>-第N期.html`，搜索页只有 `result/全库搜索.html`（beta.8）。
- database/ 内目录名含中文（热榜/up主），解包或迁移时需在支持 UTF-8 文件名的环境进行；非 CJK 环境使用不认 UTF-8 文件名的解压工具会导致数据库无法识别（本轮不改目录名，彻底改为 ASCII 属破坏性变更，留待下一个大版本带迁移处理）。
- 手改快照的 published_at 建议使用 +08:00 等显式偏移形式：Python 3.8 的 datetime.fromisoformat 原生不认 Z 后缀，dailybrief 的 parse_iso_strict 会先把末尾 Z 归一化为 +00:00 后再解析，因此 Z 可读，但手写数据统一用显式偏移更稳。
- 单文件内联下封面为 480×270 JPEG q74（≤72 KB），细节丰富的照片可能出现轻微压缩痕迹；运行环境缺 Pillow 时不重编码、只靠预算兜底，可能更早触顶退化为文字卡（beta.8）。
- 旧 result/ 目录里的 `<日期>-dailybrief-NNN/` 文件夹与 `result/index.html` 不再被读取，也不会被 cleanup 删除，需要手动清理（beta.8）。

## 7.0.0-beta.2 — 2026-12-14

发布链回填、已确认缺陷修复、死代码清理与可读性重构。

### 新增

- tools/pack.py：按 manifest 白名单打包（逐文件校验 sha256），打包前拒绝扫描（config.json、运行期目录内的文件、符号链接/重解析点、__pycache__、临时目录、日志与系统垃圾文件），生成确定性 zip，并在发布前自动调用 verify_release 自检。
- tools/verify_release.py：校验 VERSION / tag / manifest / zip 一致（逐文件哈希与字节数、重复条目、清单外文件、zip 内 manifest.json 一致性、file_count）。
- .github/workflows/test.yml：ubuntu / windows / macos × Python 3.8 / 3.12 六个组合，跑 unittest、manifest 漂移检查、doctor、pack + verify。
- references/design-notes.md：固化 beta.1 的取舍（缓存/304、宿主桥、体积降级、HTTP 永禁、NEW 语义、schema 校验）与保留期、发布包口径。
- 新增测试：test_hygiene（无未引用顶层符号）、test_golden（固定输入下 index.html 字节稳定）、test_release（发布链）、doctor snapshots 抽样、锁竞争与发布失败清理用例。

### 变更

- 热榜当天未取到时回退显示最近一期榜单，块头加日期标签并用弱化样式，状态条给出 warn 提示。
- NEW 判定改为 id + 规范化 URL 双集合：guid 漂移不再误标 NEW；保留期外重现的条目仍会标 NEW（固有语义）。
- 构建与搜索共用一次快照索引：一次 build 只扫描一次 database/（原为约 3N+1 次全树扫描）。
- prune 的封面回收由两次全库解析改为一次；inventory 先按月份/天数过滤再加载快照；分组按身份键查表。
- doctor 新增 snapshots 抽样检查（每主体最新一份 + 固定种子 5 份），坏快照会给出可执行的修复提示。
- tools/build_manifest.py 固定以 LF 写出 manifest；新增 .gitattributes（eol=lf）。
- 清理 20 余处死代码（未引用常量/函数/字段/参数），limits 常量接回 config 与 sources；history_ids 由 history_keys 取代。
- 可读性重构：cli / doctor / config / compose / render / database / fetch / search 拆分长函数、去掉重复规则与重复格式化；行为不变，由黄金测试守护。

### 破坏性变更

- 无。旧快照里多余的 zone / mode 字段读取时忽略，无需迁移。

## 7.0.0-beta.1 — 2026-12-14

首个 DailyBrief 测试版。整体重构，围绕「抓取落盘 → 离线生成」两段式重新设计。

### 新增

- **database/** 规范化快照落盘：按来源分目录（热榜 / up主 / rss），再按本地日期分目录，同一天可多次抓取；同内容重复抓取覆盖同一编号，新内容顺延 002、003。
- **result/** 每期一个离线文件夹（index.html + style.css + app.js + images/），另有全库搜索页和跳最新一期入口。
- **自定义分区**：有序分区，一个 UP 可同时出现在多个分区；不在任何分区的关注进入「关注提醒」。
- **关键词搜索**：日期页只筛当天并高亮；独立搜索页搜近 30 天、当前启用关注 + 热榜，按发布时间倒序；data.js 用脚本赋值，file:// 双击可用。
- **NEW 角标**：与更早快照对比，以前没出现过的条目标 NEW（热榜不标）。
- **未更新不显示封面**（默认关）：与昨天最新快照的条目 id 集合相同则不嵌封面。
- 新增 list（调取本月数据库）、search --refresh、cleanup --result-days、doctor check 与全局 --json。

### 变更

- 技能标识改为 dailybrief，中文显示名「每日社媒简报」，版本 7.0.0-beta.1。
- 配置统一到 skill 根目录 config.json（settings / people / zones / onboarding）。
- 页面结构固定为「热榜 + 关注提醒 + 自定义分区」，按人成块；样式全部由 assets/template/ 决定，不再有版式 / 外观设置项。
- 数据保留 30 天滚动清理，抓取结束自动执行；result/ 默认不自动删。
- 三个来源的接口、请求头、解析规则与 safe_http 安全规则保持不变；旧的缓存 / 304 / 宿主桥 / 离线模式不再保留。

### 破坏性变更

- **不再使用 SQLite**：6.3.0 的 news.db、.news-summary 状态目录、旧设置文件全部废弃。
- **不做数据迁移**：关注名单、分区、设置需要在新版本重新配置（对话里加人或手改 config.json）。
- 旧版 --workspace / --out / --kind / --fixture 等参数移除；路径固定相对 skill 目录。
- 页面从单文件 HTML 改为每期一个文件夹（含 images/），不再把封面内联成 data URI。

### 迁移

1. 使用新的 dailybrief/ 目录；旧的 news-summary/ 原样保留，可随时对照。
2. 首次运行会强制展示 8 项菜单，回 1–8 后才会执行。
3. 用 edit person / edit zone 重新录入关注与分区，或直接编辑 config.json。
4. 运行 run 抓取第一份数据并生成页面。

beta.1 的已知限制已合并到 7.0.0-beta.3 的「已知限制」小节（唯一清单，后续版本只维护那一处）。
