# Changelog

遵循 [Semantic Versioning](https://semver.org/)。6.x 内不破坏既有 CLI 参数，行为变化记于此。

## [Unreleased]

## [6.3.0] - 2026-12-12
- 6.2.3-rc.1 毕业为 stable 6.3.0；运行时行为与 rc.1 一致（owner_id + schema 7 + 并查集收养、zip 内容哈希校验、拒符号链接、identity_warnings、doctor 三态与 --release）。
- 作者署名 StarGlance（LICENSE/manifest/SKILL/README）；版本号全量同步。167 测试全绿。
- 发布前修复：Windows 上 junction 测试改为显式清理临时链接（不再因临时目录清理报 WinError 5）；网络超时/DNS/连接失败按「网络异常」重试，`PolicyError` 不再被缓存兜底或降级为 `FetchError`；SECURITY 支持版本更新为 6.3.x。

## [6.2.3-rc.1] - 2026-12-12
- 数据安全：`Item.owner_id`（关注身份）+ DB schema 7（加列不回填；旧行无法推断身份）。`person rm/mv` 改为按 `(source, owner_id)` 精确处理，同名关注不再连带删除/移动；旧行只在名称唯一时按名称兜底，同名歧义时保留并明确提示。`run` 为 B站/RSS 条目写入身份；关注区按身份优先匹配，名称只用于旧条目与 `--person`。收养改并查集，一条新条目可合并多条多键旧行。
- 发布校验：`verify_release.py` 对 zip 内每个 manifest 文件重算 SHA-256 与 bytes，并拒绝清单外文件；`pack.py` 拒绝任何符号链接（文件/目录），命中 exit 2 不生成 zip。
- 配置：`identity_warnings` 报告无法解析的 B 站 UID / RSS 地址；`load_config` 只告警不回退，`save_config` 严格拒绝，手改的 name-only 设置不再被重置。
- 修复：`--url https://space.bilibili.com/<mid>`（裸/带 query）可删除或移动只填 UID 的关注；doctor 区分「新工作区」与「运行时目录被删」，新增 `doctor check --release`（要求 manifest 存在）。
- 测试：同名隔离、legacy 歧义、空间 URL、多键合并、zip 内容篡改、符号链接、doctor 三态。

## [6.2.2] - 2026-12-12
- 精简（无运行时行为变化）：文档去重（maintain 变更记录并入 CHANGELOG，README/CHANGELOG 紧凑化）；测试 `run_cli` 合并进 `support.py`；清除死导入；示例压缩。138 测试全绿。
- 毕业为 stable 6.2.2；版本号五处同步（VERSION/SKILL/manifest/safe_http/cli）。
- 元数据定稿：LICENSE 版权人由占位符改为 StarGlance。

## [6.2.1-beta.1] - 2026-12-12
- 身份：`stable_id` 改为 原生ID→规范化URL→内容哈希→标题；`Item.native_id`（可选≤128）；DB schema 6（`native_id`/`url_key`+回填+索引）。写入按 `(source,native_id)`→`(source,url_key)`→原始URL 收养，同身份重复行并入最早行（最早 first_seen_at、最大 last_pushed_at、计 `merged_duplicates`）。schema 6 仅在列迁移成功后记录。
- 关注：按 B站UID/RSS URL 键控，名称仅显示；`person rm/mv` 支持 `--uid`/`--url` 并拒绝歧义名；RSS 无 URL 编辑时拒绝。
- 新鲜度：`mixed` 按 `mode_counts` 判定，纯缓存 mixed 不算在线、不填 `last_live_at`。
- 可观测：`run --json` 新增顶层 `partial`（推送标记失败或源报错），页面照常产出。
- doctor：新工作区视为健康（"尚未初始化，首次运行创建"）。
- 发布：新增 `tools/verify_release.py`（tag/VERSION/manifest/file_count/SHA-256/zip）；`tools/pack.py` 隐私拒绝清单，命中 exit 2 不出 zip；maintain 补发布流水线/隐私清单/schema6 升级路径。
- 测试：身份收养、关注身份、打包隐私、发布校验、可观测性。
- 修复：UI 去掉"定向搜索""下轮继续"（SKILL 触发词保留）；304 统一记 `revalidated`；SECURITY 支持 6.2.x/6.1.x；LICENSE 版权占位。
- 已知：6.2.0 旧行无 native_id 靠 URL 收养；若其 URL 也变可能重复一次（见 maintain）。

## [6.2.0] - 2026-12-12
- maintain 增「版本升级与目录迁移」（搬迁/升级/兼容矩阵/回滚/检查清单）。
- `show status` 报 `db_schema`/`settings_version`（原始设置.json）/`menu_version`；doctor 增「迁移状态」项，`--fix` 迁移 DB 并写回设置；新工作区不再误判迁移失败。
- `DEGRADED_MODES` 单一定义于 models；文档精简 −1.6KB 无能力损失。

## [6.1.0-beta.1] - 2026-12-12
- "定向搜索"→"筛选内容"（仅本地筛选，不查上游）；B站关注强制 UID/空间链接，name-only 跳过并报错（不再全站搜索兜底）；同源混合记 `mixed`+`mode_counts`；304 记 `revalidated`（不再 stale 警告）；空源记 `not-configured`；布尔设置拒绝非法值；30 人上限不再承诺不存在的轮换。
- URL 收养身份：改标题不再产生新条目/重复 NEW；同 (source,url) 多行写入合并（`merged_duplicates`）；`push_state` 上报；cleanup 可清输出根/`--out` 下归档；SourceResult 增 `mode_counts`。
- 修复：`import_v2` 报 imported/skipped；doctor manifest 标注仅生产文件。
- 发行层（无运行时变化）：README/CHANGELOG/SECURITY/CONTRIBUTING、GitHub Actions CI、examples、.gitignore。

## [6.0.2] - 2026-12-12
- 测试随包（不进 manifest）：78 例覆盖闸门/SSRF/缓存304/重试/迁移/新鲜度/归档/输出回退/HTML。
- `fetch.gather_people` 统一 B站/RSS 并发；normalize 并入 models；deliver 独立（render 不写盘）；manifest 恢复 path/sha256/bytes；文档拆 manual+maintain（带锚点目录）。
- 修复：source enable/disable 崩溃（args.enable 未定义）；归档误用 UTC；RSS 缓存键按位置→按URL；CLI 版本残留 5.0；--json 任意深度；三步降级失败补 record_run(ok=False)；render 接受 light/浅色。

## [6.0.1] - 2026-12-12
- 内部重构：deliver 并入 render、normalize 并入 models、references 合一。测试曾移出包（6.0.2 恢复）。

## [6.0.0] - 2026-12-12
- 产物统一 `<skill>/result/`（--out / NEWS_SUMMARY_OUTPUT）；新鲜度 first_seen_at/last_pushed_at + NEW + 明确无新增；缓存 7 天上限 + 条件GET/304 + 清理；并发≤6 + 退避抖动重试 + Retry-After；状态条/粘性导航/移动排版/无障碍；交付不静默失败（清封面→降清单）；抖音热词合成搜索链接。
- 修复：缓存无限复用；超体积无输出；缓存目录不清理。

## [5.0.0] - 2026-12-02
- 初始公开基线：8 项菜单、三源、单文件 HTML、doctor。