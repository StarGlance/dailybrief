# 维护说明

## 分层与职责

- 底座：paths.py（路径/锁/原子写、ISSUE_FILE_RE 与 issue_file_name）、limits.py（上限）、models.py（时间/URL/https_url/稳定 id）。
- 配置：config.py（SETTING_RULES、people_by_identity/resolve_person_any、编辑、onboarding）；网络：safe_http.py（唯一出口，HTTPS-only、公网校验、DNS 钉扎、逐跳复验、上限/deadline）。
- 来源：sources/*.py 只请求形状与解析；抓取：fetch.py 并发重试、统一 _download_image/_download_batch（头像与封面合成一批线程池 + URL→文件名缓存）、快照、清理；数据：database.py 快照/序号/最新/历史/保留期/GC/prune_results；视图与媒体：compose.py、media.py（plan_media/inline_named：缩略图重编码、单张与整期字节预算、同名去重）；构建：render.py（单文件 HTML + 内联 JSON + 身份级详情载荷）、search.py（单文件搜索页）；交互：entry.py、cli.py（薄入口）、commands.py（命令实现）、cli_text.py（纯文本）、doctor.py。
- 依赖：sources 不 import fetch；compose/render/media/search 不联网；database 不读 config；cli_text 只接数据/常量；tools/ 不导入 scripts/；写操作共用 paths.FileLock，atomic_write_text 委托字节写。
- 目录/缓存：snapshot_index 供 _build_payload 传 render；覆盖写只读一次旧快照（_choose_target 返回旧 payload 保留 avatar_file）；scan_snapshots/prune 共用 _subject_dirs；history_keys 读原始 items 字典并 safe_url 校验、不构造 Item。解析缓存为进程内 dict（(path, mtime_ns, size)），_build_payload 透传 render，run_fetch cache 传 prune→gc_covers→referenced_covers，cmd_run 共用，不用全局缓存。
- 搜索倒序去重：build_index 新→旧、快照内逆序，只对首次出现 id 构造 Item/payload，再按旧升序重放插入顺序后稳定排序（覆盖与同时间顺序不变）。搜索页是单个 result/全库搜索.html，写前逐字节比较，变化才 atomic_write_bytes；build 不再自动刷新搜索页，只在菜单 5 / search --refresh / cleanup --apply 时生成。

## 加来源

sources/ 新模块导出 SOURCE、请求常量、valid()/parse() 或 validate_feed()/parse()（上限取 limits.py，图片走 models.https_url）；fetch.fetch_person 加分支返回 items/avatar/error（get_json/get_text）；models.SOURCE_LABELS、subject_dir_name、database.subject_root/paths、config.PLATFORMS 与人校验补规则；加 fixtures/测试并确认 safe_http 唯一出口。

## 模板、内联数据与前端

page.html 占位符：{{PAGE_TITLE}} {{DATE}} {{DATE_LABEL}} {{META}} {{STATUS}} {{TOC}} {{CONTENT}} {{FOOTER}} {{STYLE}} {{DATA}} {{UI_JS}} {{APP_JS}}（单遍替换：只扫描模板原文，模板内未登记占位符报错；标题/摘要等内容中的 {{ 原样保留）。数据以内联 `<script id="dailybrief-data" type="application/json">` 承载，字段 date、data_date、totals、status（文本数组）、details、assets（文件名→data URI）；PAGE_DATA_MAX_BYTES=2 MB、整页 PAGE_HTML_MAX_BYTES=4 MB、整期图片 PAGE_MAX_IMAGE_BYTES=900 KB。details 按身份唯一键 detail-N，每关注最多 DETAIL_ITEMS_MAX=20 条：关注 n=名字、s=来源显示名、t=总条数、a=头像文件名、z=该 UP 所属全部分区、i=条目数组；条目 i=id、t=标题、s=摘要、u=URL、r=来源显示名、a=作者、p=本地时间标签、n=是否 NEW（0/1）、c=封面文件名。

每期只写一个 result/<日期>-第N期.html（UTF-8 BOM）；首屏卡片直接内联 data URI 并带 data-asset="文件名"，详情载荷只传文件名，详情卡复用页面上同名 img 的 src，所以同一张图在 HTML 里只出现一次；初始 HTML 无 .detail-view/.detail-card。app.js 首次点击头像时按内联 JSON 用 createElement/createTextNode/textContent 构建 .detail-view（role=dialog、aria-modal、aria-labelledby=detail-title-N）并缓存复用，关闭只隐藏；浮层不锁 body 滚动（overscroll-behavior:contain），因此开关详情零重排；Escape/←返回关闭、aria-hidden/inert、Tab 焦点环、关闭恢复焦点与滚动；不接 history/popstate；详情卡无 data-search；JSON 均经 json_for_script 转义。search.html 占位符 {{RANGE_LABEL}} {{META}} {{FOOTER}} {{BACKLINK}} {{STYLE}} {{DATA}} {{UI_JS}} {{SEARCH_JS}}；内联顺序 data → ui.js → app.js 或 search.js。

ui.js（ES5、无依赖、file:// 可用）是共享基础：按单一 GROUPS 生成 .colswitch 的 label/按钮（无 JS 时 .colswitch:empty 隐藏）；只读写六键 localStorage（dailybrief-cols-{hot,follow,search}-{desktop,mobile}），≤640px 判 mobile，写 html 的 data-hot-cols / data-follow-cols / data-search-cols / data-layout-max 并移除本页不存在组属性；主题、reduced-motion、安全 URL/图片解析（resolveAsset 先找 img[data-asset] 再查 assets）、highlightText、cardNode 统一在此；search.js/app.js 只写各自行为。CSS 用 --hot-cols / --follow-cols / --search-cols 驱动 .hotlist / .blockgrid / .results，--wrap-max 随 data-layout-max（1→760px…6→2040px）。脚本无网络/定时器/eval/innerHTML，文本仅 textContent，外链仅 http(s)，跳转仅同目录 `<期>.html`；原生 click 同步生效；仅工具栏/详情头栏可 backdrop-filter（@supports 渐进启用，默认与 reduced-transparency 为实色），内容卡片不透明；transform 过渡 ≤100ms 且 reduced-motion 关闭，滚动/top/恢复用 auto；contrast more 增强边框与激活态。

卡片带 data-id，app.js 按 data-id 去重计数（共 N 条 / 匹配 V / N）；详情卡在 .sec/.person 外且无 data-search；同一关注跨分区只一个详情节点、头像都指向同一个 detail-N。改模板后重建 manifest；搜索页逐字节比较，模板/ui.js 变化会重写。

## 测试与发布

测试：python -m unittest discover -s tests。用临时目录/fixtures、不联网；tests/support.py 提供 temp_skill、make_item、seed_person_snapshot、seed_hot_snapshot、run_cli/run_json。test_e2e 覆盖全链路；test_hygiene 只统计 scripts/ 顶层符号的生产引用（测试不计，显式入口允许表）；test_golden 锁定固定输入的单文件哈希与内联数据块哈希；test_release 覆盖 pack/verify/拒绝扫描与 tests/tools/docs 随包。docs/porting-invariants.md 记录契约，review-response-7.0.0-beta.2.md 原样保留。run_tests.py 与 support.py 设 sys.dont_write_bytecode=True；pack 拒绝 __pycache__/临时残留，打包前先清。仓库根含 .github/workflows/ci.yml（ubuntu/windows/macos × Python 3.8/3.12：tests、manifest 漂移、doctor、pack+verify）、.gitignore（排除 config.json、database/、result/、dist/ 等）与 .gitattributes（eol=lf）；三者不入 manifest 与发布 zip。仓库根 .git 由 pack 忽略但不入包（嵌套 .git 仍拒绝）。本地测试、doctor、pack/verify 必跑；运行 doctor 或 CLI 前设 PYTHONDONTWRITEBYTECODE=1（或打包前清 __pycache__），否则 pack 会因拒绝扫描失败。改模板/渲染后 DAILYBRIEF_UPDATE_GOLDEN=1 python tests/test_golden.py 更新两哈希。

发布：① 更新 VERSION 并同步 SKILL.md metadata.version、safe_http.USER_AGENT、cli.py DESCRIPTION；更新 CHANGELOG.md（历史不改写，known limits 唯一小节只追加必要条目）。② python tools/build_manifest.py 重建 manifest.json：38 个生产文件（含 scripts/commands.py、scripts/cli_text.py、scripts/media.py、assets/template/ui.js；不含 config.json、database/、result/、tests/、tools/、docs/；LF 写出）。③ python tests/run_tests.py 与 python scripts/cli.py doctor check。④ python tools/pack.py --out <路径>/dailybrief-<版本>.zip --tag v<版本>，再 python tools/verify_release.py --zip <路径>/dailybrief-<版本>.zip --tag v<版本> --sha256 <sha256>：pack 收 38 个生产文件+manifest.json+tests/tools/docs 普通文件，打包前拒绝扫描 config.json、database/、result/ 内文件、符号链接/重解析点、__pycache__、临时目录、日志、系统垃圾文件（仓库根 .git 忽略不入包，嵌套 .git 仍拒绝），命中退出 2 不产 zip；verify 校验 tag/VERSION/manifest/逐文件哈希、重复条目、清单外文件、manifest 一致性、EOCD（拒绝注释与尾部字节）、坏压缩流及可选 --sha256，不通过退出 1。⑤ 解压 zip 到临时目录再跑 doctor check 与 tests/run_tests.py（应无跳过项）；浏览器 file:// 打开最近一期与 result/全库搜索.html，确认单文件内联资源、三组六键列数、等高卡片、头像/首字与动态详情（返回/Esc/焦点/滚动、布局不变）、页内搜索、搜索封面卡与回退、主题、跳转正常且控制台 0 错误。tag/push 维护者执行；CI 工作流在仓库 .github/ 中，不随 zip 发布。
