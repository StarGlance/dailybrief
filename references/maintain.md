# 维护说明（v8.0.0）

## 分层与职责

- `scripts/shared/`：`constants.py`（上限与常量、版本）、`time.py`（本地时区、严格 ISO 解析、日期运算）、`paths.py`（路径、日期/run_id/媒体名校验、`is_within`、快照相对路径规则、版本读取）。零业务依赖。
- `scripts/domain/`：纯规则，不碰 I/O。`errors.py`（错误码 → `ErrorPayload`/退出语义）、`identity.py`（URL/UID/RSS key 规范化、`stable_id`、content fingerprint、`config_sha256`）、`models.py`（Item 规范化、清洗、`normalize_url`/`https_url`/`safe_url`、`normalize_item`）、`config_rules.py`（设置项规则表、关注/分区编辑、onboarding）、`snapshot_rules.py`（快照 payload、校验、`choose_target`、封面/头像字段规范化）、`diff_rules.py`（NEW/漂移/规划/汇总/封面映射）、`rotation.py`（30 人轮转窗口）、`gate.py`（门禁状态机与 30 分钟 TTL）、`state.py`（`_state.json` 构建与校验）。
- `scripts/ports/`：`clock.py`（Clock 协议 + FakeClock）、`http.py`（HttpClient/HttpResponse/HttpError/HttpStatusError）、`repositories.py`（Repository 协议）、`media.py`（MediaProcessor 协议）、`staging` 协议并入 repositories；适配器只依赖 ports 与 domain。
- `scripts/adapters/`：`atomic_fs.py`（原子写、sha256）、`lock_filelock.py`（LockFactory，filelock）、`schema_jsonschema.py`（draft 2020-12 校验）、`images_pillow.py`（可选 Pillow，魔数/尺寸/重编码）、`json_repository.py`（config/快照/state/covers/result/清理/GC）、`ssrf_policy.py`（URL 解析、公网校验、DNS 钉扎）、`http_urllib3.py`（唯一网络出口）、`retry_tenacity.py`、`feed_secure.py`（DTD/ENTITY 拒绝、深度与条数限制、feedparser 解析）、`staging_store.py`（staging 文件与校验）、`commit_journal.py`（journal 状态机与可重入应用）、`sources/{bilibili,douyin,rss}.py`（请求形状与解析，不直接发网络以外的写操作）。
- `scripts/presentation/`：`composer.py`（区块顺序、状态、新鲜度）、`page_data.py`（内联 JSON 紧凑载荷）、`inline_media.py`（缩略图规划、单张/整期字节预算、同名去重）、`renderer.py`（单文件日期页/搜索页、模板单遍替换、json_for_script）。不联网、不读写数据库，只接 Repository 只读方法与内存数据。
- `scripts/usecases/`：`web_read.py`（门禁 → 选主体 → 并发抓来源 → 写 staging）、`compute_diff.py`、`grab_media.py`、`commit_update.py` + `adapters/commit_journal.py`、`render_issue.py`、`refresh_search.py`、`inspect_data.py`、`maintain_data.py`（cleanup/check）、`run_today.py`（固定编排）。用例只依赖 domain、ports 与传入的配置/数据。
- `scripts/commands/`：14 个 Click 命令薄壳，统一 `_common.py`（`CliState`、`json_option`、`emit`、`edit_config`、`resolve_target`、`validate_date_option`、`close_quietly`）；`cli.py` 是唯一入口（把任意位置 `--json/--debug` 提前、统一错误 JSON 与退出码 2）；`cli_text.py` 只接数据/常量；`bootstrap.py` 提供 `AppContext` 与 `build_app`。
- 依赖方向：`commands → usecases → domain/ports ← adapters`；`usecases` 可调用 `presentation`（渲染/搜索用例）；`presentation` 只读仓储端口不写库；`adapters.sources` 不 import `usecases`；`domain` 不 import 任何 adapter；`tools/` 不 import `scripts/`；静态看守以 `tests/contract/test_docs_and_hygiene.py` 为准。

## 加来源

1. `adapters/sources/` 新模块导出 `SOURCE`、请求常量、`valid()/parse()` 或受限解析函数；上限取 `shared/constants.py`，图片 URL 走 `domain.models.https_url`。
2. `usecases/web_read.py` 的任务计划与执行分支加入该来源；`usecases/grab_media.py` 的封面提取加入该来源；`domain/identity.py` 的目录名/身份规则、`domain/diff_rules.py` 的 `snapshot_rel_path`、`domain/identity.py` 的 `SOURCE_ORDER`/`SOURCE_LABELS` 同步。
3. `domain/config_rules.py` 的 `PLATFORMS` 与人校验规则补规则；`schemas/config.schema.json` 允许新平台枚举；补 fixture（放在 `tests/fixtures/v701/` 之外的新目录）与 unit/integration 测试，并确认网络仍只经 `adapters/http_urllib3.py`。

## 模板、内联数据与前端（与 v7 冻结一致）

- 模板占位符：`page.html`：`{{PAGE_TITLE}} {{DATE}} {{DATE_LABEL}} {{META}} {{STATUS}} {{TOC}} {{CONTENT}} {{FOOTER}} {{STYLE}} {{DATA}} {{UI_JS}} {{APP_JS}}`；`search.html`：`{{RANGE_LABEL}} {{META}} {{FOOTER}} {{BACKLINK}} {{STYLE}} {{DATA}} {{UI_JS}} {{SEARCH_JS}}`。单遍替换：只扫描模板原文，模板内未登记占位符报错；标题/摘要中的 `{{` 原样保留。
- 内联数据：`<script id="dailybrief-data" type="application/json">`，字段 `date`、`data_date`、`totals`、`status`（文本数组）、`details`、`assets`（文件名 → data URI）；`PAGE_DATA_MAX_BYTES=2 MB`、`PAGE_HTML_MAX_BYTES=4 MB`、`PAGE_MAX_IMAGE_BYTES=900 KB`。`details` 按身份唯一键 `detail-N`，每关注最多 20 条：关注 `n/s/t/a/z/i`，条目 `i/t/s/u/r/a/p/n/c`。
- 每期只写一个 `result/<日期>-第N期.html`（UTF-8 BOM）；首屏卡片内联 data URI 并带 `data-asset="文件名"`，详情载荷只传文件名，详情卡复用页面上同名 img 的 src；初始 HTML 无 `.detail-view/.detail-card`。app.js 首次点击头像用 `createElement/createTextNode/textContent` 构建并缓存复用，关闭只隐藏；JSON 均经 `json_for_script` 转义。
- `ui.js`（ES5、无依赖、file:// 可用）生成 `.colswitch`、读写六键 localStorage、主题、安全 URL/图片解析、`highlightText`、`cardNode`；`search.js`/`app.js` 只写各自行为。脚本无网络/定时器/eval/innerHTML，外链仅 http(s)，跳转仅同目录 `<期>.html`。
- 改模板/渲染后：`DAILYBRIEF_UPDATE_GOLDEN=1 python3 -m pytest tests/contract/test_golden_and_assets.py` 更新两哈希，再重建 manifest 并跑全量测试。

## 测试与检查

- 离线测试：`python3 tests/run_tests.py` 或 `python3 -m pytest tests -q`；用临时 skill 副本与 `FakeHttp`，零真实网络；Pillow 有/无两组路径由 `tests/support.py` 的 fake media 与可选导入覆盖。
- 覆盖率：`python3 -m pytest tests --cov=scripts --cov-report=term-missing`（需 `requirements-dev.lock`）。
- 自检：`PYTHONDONTWRITEBYTECODE=1 python3 scripts/cli.py check --json`（`--probe-write` 会实际写探针文件）；`check` 只读运行环境，不修改发布物。
- 真实联网冒烟：`python3 tools/live_canary.py --allow-network [--url https://... --name 名称]`，在临时目录复制运行，不读真实配置；退出码 0/1/2（1 未授权或环境错误，2 任务失败如 `E_FETCH_ALL`），不作为稳定性保证、不阻塞离线测试。
- 旧行为映射：`docs/behavior-matrix.json` / `.md` 记录 v7 283 个旧测试 → 行为契约 → v8 测试；`tests/legacy_v701/test_behavior_matrix.py` 用 AST 校验每个目标测试存在且 283 项无缺口。
- 文档一致性：`tests/contract/test_docs_and_hygiene.py` 校验版本四处一致（`VERSION`、`SKILL.md`、`pyproject.toml`、`shared/constants.py` 与 `cli.py` DESCRIPTION）、agents YAML 无旧命令、文档与锁文件齐全、脚本直接 `import cli_text`。

## 锁文件

- `requirements.lock`：核心运行依赖及全部传递依赖，含 PyPI 包哈希。
- `requirements-image.lock`：可独立安装的核心 + Pillow 完整哈希锁。
- `requirements-dev.lock`：可独立安装的核心 + Pillow + pytest/hypothesis/pytest-cov 完整哈希锁。
- 锁文件由成熟工具 [pip-tools](https://github.com/jazzband/pip-tools) 的 `pip-compile --generate-hashes --no-header --no-annotate` 生成；不要用 Agent 手写哈希。三份锁互不依赖，直接 `python3 -m pip install -r <锁文件>` 即可；升级后先跑离线测试 + golden，再重建 manifest。

## 发布流程

1. 更新 `VERSION`，同步 `SKILL.md` frontmatter `metadata.version`、`pyproject.toml` `version`、`scripts/shared/constants.py`、`scripts/cli.py` DESCRIPTION、**pyproject 与 SKILL 一致**；更新 `CHANGELOG.md`（不改历史）与 `docs/`。
2. 清理缓存：删除 `scripts/**/__pycache__`、`tests/**/__pycache__`、`.pytest_cache`；确认根目录没有 `config.json`、`database/`、`result/`、`dist/`。
3. `python3 tools/build_manifest.py` 重建 `manifest.json`（覆盖 scripts、assets、schemas、references、docs、agents、tools、tests、锁文件与根文档；不含自身、运行数据与缓存）。
4. `python3 -m pytest tests -q` 全绿；`PYTHONDONTWRITEBYTECODE=1 python3 scripts/cli.py check --json`。
5. `python3 tools/pack.py --out <包目录>/dailybrief-<版本>.zip --tag v<版本>`；`python3 tools/verify_release.py <zip> --tag v<版本> --sha256 <sha256>`（失败退出 1）；输出 zip 必须在 skill 根目录之外。
6. 解压 zip 到临时目录，重跑 `python3 -m pytest tests -q` 与 `python3 scripts/cli.py check --json`；浏览器 `file://` 打开最近一期与 `result/全库搜索.html` 目检。
7. tag、push、Release 只在用户明确要求时执行。

`pack.py` 拒绝：`config.json`、`database/`、`result/`、`staging/`、`dist/`、`.git/`、`__pycache__`、`.pytest_cache`、`.venv/`、临时/日志/锁文件、符号链接、嵌套 `.git`、与当前文件不一致的 `manifest.json`；`verify_release.py` 额外拒绝：非 `dailybrief/` 前缀、绝对路径、`..`、反斜杠、盘符、NUL、`.`/空段、重复条目、重复规范化路径、符号链接条目、非固定时间戳、EOCD 注释/尾部数据、坏压缩流、CRC 失败、单文件/总解压超限、压缩比过高、manifest 版本/排序/文件集合/逐文件哈希不符、可选 `--sha256`/`--tag` 不符。