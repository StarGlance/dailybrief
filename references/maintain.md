# 信息总结 · 维护指南

改代码、加源、改 schema、迁移、测试、发布前读本文。运行时用法见 manual.md。

## 目录
- [版本升级与目录迁移](#版本升级与目录迁移)
- [目录与分层](#目录与分层)
- [加一个源](#加一个源)
- [改-schema](#改-schema)
- [数据迁移](#数据迁移)
- [测试](#测试)
- [发布](#发布)
- [安全底线](#安全底线)
- [状态语义速查](#状态语义速查)

## 版本升级与目录迁移

给执行升级的 AI agent：按顺序做，不要跳步。

### A. 迁移到新机器 / 新目录
1. 复制整个 skill 目录（含 scripts/assets/references/agents/SKILL.md/manifest.json/VERSION）。
2. 复制旧 `result/` 到新目录 `result/`；不复制也能运行，但历史归档丢失。
3. 用户数据不随 skill 走：`<workspace>/设置.json` 与 `<workspace>/.news-summary/` 留在原工作区；工作区也搬家时整目录拷走，`--workspace` 指向新路径。
4. 验证：`python <new>/scripts/cli.py --workspace <ws> show status`，确认「结构」与「输出」正确、条目数不变。

### B. 升级到新版本
0. 升级前：记下 `--version`；`doctor backup --what all --json` 并记录备份文件名；手工复制 `result/` 与整个 `.news-summary/`（backup 只覆盖 DB 与设置）；不要删除旧目录。
1. 解压新版本到新目录，不覆盖旧目录。
2. 旧 `result/` 合并进新 `result/`，同日归档以新生成者为准。
3. 用原工作区：`show status` → `doctor check --fix`（自动迁移 DB 4/5→6、把旧设置写回当前版本）→ `run --dry-run` → `run`。
4. 提示 B 站缺 UID 时补 `--uid`/空间链接；其他失败按 manual 排障。
5. 确认无误后再删除旧目录。

### C. 版本兼容矩阵
- 5.x → 6.x：自动（设置 V3→V4、DB 4→6）；人工：产物改到 `<skill>/result/`、搜索改名筛选、B 站 name-only 补 UID。
- 6.0 → 6.1：无自动；人工：B 站 name-only 补 UID（身份用 URL 收养）。
- 6.1 → 6.2：无。
- 6.2 → 6.2.1：自动（DB 5→6：加 `native_id`/`url_key` 并回填 url_key）；人工：无。旧行没有原生 ID，靠 URL 收养补齐；旧行连 URL 也变了时可能重复一次。
- 6.2.1 → 6.2.2：无自动迁移；纯文档/测试精简，运行时行为不变。
- 6.2.2 → 6.3.0：自动（DB 6→7：加 `owner_id`，不回填——旧行无法推断关注身份）；人工：无。同名关注的旧条目会保留到保留期结束。

### D. 回滚
- 旧版本读不了更高的 schema（6.2.2 及更早读不了 7；6.2.0 只认 5）；回滚必须恢复第 0 步的 DB 备份。
- 不要用 `--snapshot latest`（升级后可能又生成新备份）。
- 停用新目录 → 切回旧目录 → `doctor restore --snapshot <第 0 步记录的精确文件名> --what db`。
- `result/` 与 `.news-summary/` 靠第 0 步的手工复制。

### E. 禁止
- 不要用旧 `scripts/` 覆盖新目录（manifest 哈希会失败）。
- 不要删 `.news-summary/`；不要手改 `news.db` 或设置.json 的英文键。
- 不要在手机端升级或首次运行。

### F. 检查清单
- [ ] `--version` 等于目标版本
- [ ] `doctor check --fix` 的「迁移状态」为 ok
- [ ] 条目数不少于升级前，`run --dry-run` 符合预期
- [ ] 首次 `run` 正常生成，`result/` 下入口与归档存在

## 目录与分层

```text
SKILL.md                 模型入口：STOP 协议、菜单→动作、命令、边界
VERSION / LICENSE        版本号 / MIT
manifest.json            生产文件清单 + SHA-256 + bytes（不含 tests/、result/）
agents/                  豆包/OpenAI 宿主默认 prompt
assets/                  defaults.json、template.html、schema/(settings+contracts)
references/              menu.md（菜单原文）、manual.md（运行手册）、maintain.md（本文）
result/                  交付物（运行生成，不进 manifest）
scripts/                 cli entry paths config models contracts normalize 已并入 models
                         safe_http fetch compose images render deliver store doctor
scripts/sources/         douyin_hot bilibili rss（__init__ 注册 SOURCES）
tests/                   unittest + support.py + fixtures（在 zip 内，不进 manifest）
```

分层红线（改代码时别打破）：
- `entry` 只管菜单与 onboarding 状态；`cli` 只做命令分派与闸门。
- `safe_http` 是唯一网络出口；`fetch` 管抓取顺序/缓存/重试，并用 `gather_people` 统一 B 站/RSS 的并发聚合。
- `sources/*` 只解析，不直接联网、不反向依赖 compose；归一化统一走 `models.normalize_item/normalize_many`。
- `models` 管数据契约与归一化；`contracts` 在每个边界做 schema 校验；`config` 管设置加载/校验/迁移/中英映射。
- `compose` 只聚合出 ViewModel；`images` 只补封面（data URI）。
- **`render` 只渲染 HTML，不写盘、不联网；`deliver` 只交付写盘（入口+归档+体积降级），不联网。** 两者分开，别把写盘塞回 render。
- `store` 管 SQLite/锁/快照/保留；`doctor` 管自检/备份/恢复/清理；`paths` 管路径安全与原子写。

## 加一个源

1. `scripts/sources/` 加模块，导出 `fetch(spec, config, fetcher) -> SourceResult`；每人一任务的并发用 `fetch.gather_people(source, people, worker, unit)`，worker(person) 返回 `(items, mode, fetched_at, error, budget_skipped)`。
2. `sources/__init__.py` 注册进 `SOURCES`。
3. `config.py` 加开关键（`_SOURCE_KEYS`）+ 更新 `settings.schema.json` 的「源」。
4. `assets/defaults.json` 的 sources 加默认值。
5. `contracts.schema.json` 的 `Item.source` enum 加新值。
6. 加 fixture（成功+失败），`test_e2e` 覆盖降级。
7. manual.md 写能力限制与开关，本文分层不变。
8. 源模块不直接联网，统一走 Fetcher（get_json/get_text）。

## 改 schema

- `settings.schema.json` 是用户设置（中文键）；`contracts.schema.json` 是运行时（Item/SourceResult/Section/ViewModel/ReportSpec）。
- 改字段须同步：`defaults.json`、`config.py` 映射/迁移、`contracts.py` 校验、测试、manual.md。
- **新增字段一律非 required**，保证旧数据/旧缓存仍可校验；删除字段要先兼容一代。
- 不允许只写 schema 不校验；`validate_instance` 在每个边界调用。

## 数据迁移

- DB：`SCHEMA_VERSION` 5→7，`Store.init()` 用 `PRAGMA table_info` 检测后 `ALTER TABLE`：`first_seen_at/last_pushed_at`（首次加列回填）、`native_id`、`url_key`（首次加列时用 Python 逐行 `normalize_url` 回填）、`owner_id`（**不回填**：旧行无法推断是哪个关注，猜错会删错），并建 `(source, native_id)`、`(source, url_key)`、`(source, owner_id)` 索引。迁移前自动备份 + `integrity_check`；**列迁移成功后才写 `schema_version`**，中途崩溃不会把旧库标成新版本。
- 设置：`SETTINGS_VERSION` 保持 4；V3 自动补 `安全.允许HTTP=false`、`内容.归档天数=90`。
- 菜单：`MENU_VERSION` 保持 4；只有编号变化才 bump，否则老用户被迫重新 onboarding。
- 缓存：结构不变；7 天年龄上限。RSS 缓存键按订阅 URL（位置无关），B 站按 UP。

## 测试

测试套件在 zip 内（`tests/`），但**不进 manifest**（开发态）。本地跑：

```bash
python3 -m compileall -q scripts tests
python3 -m unittest discover -s tests -v
```

必须覆盖：onboarding 闸门与 menu 原样；SSRF/重定向/快照路径；inbox 与缓存状态（含 7 天上限、304）；429 重试/404 不重试；设置 V3→V4 与坏设置回退；first_seen_at 保留与 new 判定；同日 0 新增不覆盖归档；输出根与只读回退；升级状态（db/settings/menu）；fixture 全链路降级。

fixture 日期必须由 `tests/support.py` 改写成“最近”，禁止写死绝对日期（会变成定时炸弹）。`support.py` 还提供 `run_cli`/`make_item` 共用助手。接口搬家时只改 import：归一化在 `models`（不再在 compose/normalize），交付在 `deliver`。

## 发布

```bash
# 1. 静态检查与单测
python3 -m compileall -q scripts tests tools
python3 -m unittest discover -s tests -v
# 2. 重建 manifest.json（生产文件清单 + SHA-256 + bytes）
python3 tools/build_manifest.py
# 3. 打包：内置隐私拒绝清单，命中即 exit 2 且不生成 zip
python3 tools/pack.py dist/news-summary-vX.Y.Z.zip
# 4. 校验 tag / VERSION / manifest / zip
python3 tools/verify_release.py --tag vX.Y.Z --root . --zip dist/news-summary-vX.Y.Z.zip
# 5. 干净目录复测
unzip -q dist/news-summary-vX.Y.Z.zip -d /tmp/release
cd /tmp/release/news-summary
python3 -m unittest discover -s tests
python3 scripts/cli.py --version
python3 scripts/cli.py --workspace /tmp/ws doctor check --fix --release
```

- **打包拒绝清单**（`tools/pack.py`）：目录 `.news-summary/`、`logs/`、`cache/`、`inbox/`、`backups/`、`covers/`；文件 `设置.json`、`设置.last-good.json`、`.env`、`.env.local`、`news.db*`、`*.log`、`*.sqlite*`；`result/` 只允许 `.gitkeep`（产物请用 `--out`）。命中即打印全部路径并 `exit 2`，**不生成 zip**；`.env.example` 允许。文件与目录的**符号链接一律拒绝**（`os.walk(followlinks=False)` + 显式 `is_symlink` 剪枝；否则 `zipfile.write` 会把仓库外的内容打进包）。
- **zip 里带 `tests/`，manifest 不列 tests/**（沿用 v6.0.0 约定，保证可自测又不污染生产清单）。manifest 只列生产文件：不含 result/、tests/、__pycache__、zip 自身，也不含 README、CHANGELOG、SECURITY、CONTRIBUTING、.github/、examples/、tools/ 等发行文件；每项 `path/sha256/bytes`。
- 版本号同步五处：`VERSION`、`SKILL.md` frontmatter `metadata.version`、`manifest.json`、`safe_http.USER_AGENT`、`cli.py` docstring 与 parser description。
- `tools/verify_release.py` 校验：tag（可带/不带 `v`）与 `VERSION` 一致、`manifest.version` 与 `VERSION` 一致、`file_count` 与列表长度一致、工作树逐文件 SHA-256 与 bytes、**zip 内每个 manifest 文件重算 SHA-256 与 bytes**（同名不同内容即失败）、zip 内无禁止文件且 `result/` 只有 `.gitkeep`、**拒绝清单外文件**（允许：`VERSION`/`manifest.json`/README/CHANGELOG/SECURITY/CONTRIBUTING/.gitignore/result/.gitkeep，以及 `tests/`、`tools/`、`examples/`、`.github/` 前缀）、manifest 每个文件都在 zip 内。
- `release.yml` 顺序：tag 校验 → 测试 → 打包 → `verify_release` → 干净目录复测（compileall + 单测 + `--version` + `doctor check --fix --release`）→ 发布。
- 解压后须能直接 `python3 scripts/cli.py --version`；路径不写死用户目录。
- `doctor check` 会校验 manifest 版本与逐文件 SHA-256；发布前必须全绿。
- 发布说明只写能力/限制/安装与“测试在包内、不在 manifest”，不写内部 schema 细节。

## 安全底线

唯一网络出口 `safe_http`、无 JS/外链、路径校验与日志脱敏的完整清单见 `SECURITY.md`；发布前跑安全测试，不能只写“已修复”。

## 状态语义速查

来源 mode：live / revalidated（304 复验，不算降级）/ cache / stale-cache / mixed（同源混合，按 mode_counts 判在线；纯缓存 mixed 不算在线、不填 last_live_at）/ not-configured（未配置）/ inbox / fixture / offline。条目身份优先级：native_id → 规范化 URL → 内容哈希 → 标题。关注身份：B站 UID / RSS 订阅 URL；条目 `owner_id` 记录该身份，旧行（空串）按名称兜底、同名歧义不清理。完整版本历史见 `CHANGELOG.md`。