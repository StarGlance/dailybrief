# v7 → v8 行为迁移矩阵

> 旧测试清单取自 `dailybrief-7.0.1` 的 283 个测试（快照见 `tests/fixtures/v701/legacy_tests.json`），逐项映射到 v8 的行为契约与测试。
> v8 改变了模块边界（从单文件脚本到分层架构），因此不追求「只改 import」：每条旧用例的断言由 v8 的等价或更强测试承接，逐项对应关系见 `docs/behavior-matrix.json` 的 `cases` 数组；本页给出模块级汇总，`tests/legacy_v701/test_behavior_matrix.py` 会静态校验 283 项无缺口、每个目标测试真实存在。

| v7 旧测试模块 | 数量 | v8 行为契约 | v8 承接测试（节选） |
|---|---:|---|---|
| `tests/test_cli.py` | 25 | CLI 命令面、--json 任意位置、退出码 0/2、结构化错误与文本输出 | test_version_help_and_no_args, test_legacy_commands_are_gone, test_structured_errors_for_bad_arguments, test_json_flag_anywhere_and_stdout_discipline … |
| `tests/test_compose.py` | 10 | 快照/状态组装、NEW 与漂移、覆盖规划、状态条与区块顺序 | test_plan_subject_diff_status_and_totals, test_drift_matrix_new_flags, test_drift_matrix_classify_changes, test_choose_target_new_overwrite_sequence … |
| `tests/test_config.py` | 19 | config 身份向量、关注/分区/设置规则、onboarding 与门禁、坏配置报错不静默重置 | test_person_identity_vectors, test_config_vectors_people_and_resolve, test_resolve_ambiguous_name_returns_empty, test_add_person_updates_existing_and_renames … |
| `tests/test_database.py` | 21 | 仓储快照/序号/最新/历史、保留期、GC、result 清理、config 锁、URL 缓存 | test_repository_snapshot_roundtrip_and_validation, test_repository_url_cache_covers_and_gc, test_repository_baseline_changes_on_snapshot_and_state, test_repository_prune_date_dirs_and_results … |
| `tests/test_docs.py` | 23 | 文档/版本/agents/锁文件一致，无旧命令残留，不变量与迁移映射随包携带 | test_version_files_agree, test_skill_and_agents_use_v8_commands, test_docs_and_locks_exist, test_known_limits_and_invariants_present … |
| `tests/test_doctor.py` | 9 | check 环境自检、只读默认、--probe-write、manifest 一致性、问题定位 | test_check_command_detects_problems_and_probe_write, test_check_manifest_roundtrip, test_offline_command_matrix_via_subprocess |
| `tests/test_e2e.py` | 9 | 全链路 web-read→diff→grab→update→render、单文件产物、重复抓取、搜索刷新、部分失败与恢复 | test_full_pipeline_json_steps, test_run_one_shot_and_repeat_dedup, test_run_with_subject_filter_ignores_hot, test_partial_failure_continues_and_marks_error … |
| `tests/test_entry_gate.py` | 9 | 菜单门禁 first-run/awaiting/ready、0 等同 8、30 分钟 TTL、每次开场重新武装、--force 规则 | test_onboarding_mark_choose_and_ttl, test_gate_decide_states, test_gate_mark_only_and_choose_decisions, test_gate_update_after_fetch_closes_waiting … |
| `tests/test_fetch.py` | 27 | 并发抓取、部分失败、全部失败、重试策略、快照/状态写入、轮转、媒体下载与缓存 | test_full_pipeline_json_steps, test_partial_failure_continues_and_marks_error, test_all_sources_fail_keeps_run_and_no_render, test_empty_results_are_not_errors … |
| `tests/test_golden.py` | 3 | 固定资产与页面/DATA 两个 golden 哈希逐字节冻结 | test_fixed_assets_unchanged, test_golden_page_hash_matches_v7, test_golden_search_page_and_idempotent, test_golden_page_is_deterministic_across_sequence … |
| `tests/test_hygiene.py` | 1 | 脚本依赖方向与符号引用卫生（presentation 不写库、domain 不依赖适配器、直接 import cli_text） | test_script_layering_and_hygiene, test_behavior_matrix_targets_exist |
| `tests/test_new_and_blocks.py` | 13 | NEW 判定与漂移矩阵、新鲜度三态、未抓取不隐藏封面、状态条 | test_drift_matrix_new_flags, test_drift_matrix_classify_changes, test_apply_cover_mapping_and_build_snapshot_for_diff, test_snapshot_avatar_cover_normalization … |
| `tests/test_paths_lock.py` | 7 | 路径校验、原子写、单写者锁、锁超时 E_BUSY、跨进程互斥 | test_paths_validate_date_run_media, test_paths_safe_component_and_is_within, test_paths_snapshot_rel_structure_rules, test_time_parsing_helpers … |
| `tests/test_release.py` | 21 | manifest/pack/verify 白名单、确定性、符号链接与恶意 ZIP（路径穿越/重复/尾部数据/压缩炸弹）防护 | test_manifest_lists_sorted_files_without_self, test_manifest_excludes_runtime_artifacts_and_rejects_symlink, test_pack_roundtrip_is_deterministic_and_verifies, test_pack_rejects_output_inside_root … |
| `tests/test_render.py` | 28 | 单文件日期页/搜索页、CSP 与转义、三态新鲜度、列布局、详情复用、图片预算与去重、UTF-8 BOM | test_golden_page_hash_matches_v7, test_golden_page_is_deterministic_across_sequence, test_fixed_assets_unchanged, test_render_options_and_errors … |
| `tests/test_safe_http.py` | 18 | urllib3 唯一出口、HTTPS-only、SSRF/私网/混合解析拒绝、DNS 钉扎、重定向复验、上限/deadline、RSS DTD 拒绝 | test_parse_target_accepts_https_and_normalizes, test_parse_target_rejects_unsafe, test_is_public_ip, test_resolve_and_pin_public_and_mixed … |
| `tests/test_search.py` | 23 | 全库搜索倒序去重、排序与缺时间置底、单文件搜索页、changed 幂等、封面回退、模板/布局变化重写 | test_golden_search_page_and_idempotent, test_full_pipeline_json_steps, test_render_options_and_errors, test_offline_command_matrix_via_subprocess |
| `tests/test_sources.py` | 17 | B 站/抖音/RSS 匿名化 fixture 解析、条数上限、空结果合法、失败不阻塞、https_url 升级 | test_bilibili_source_parsing, test_douyin_hot_source_parsing, test_rss_source_fetch_and_key, test_bilibili_fetch_person_via_fake_http … |
| **合计** | **283** | — | — |

## 迁移说明

- `test_cli` / `test_entry_gate` / `test_doctor`：旧 `entry`/`edit`/`show`/`doctor` 等命令已按 v8 命令目录重排；门禁状态机、30 分钟 TTL 与 `--mark-only` 重新武装语义保留，测试改为经 `menu` 与统一 JSON 错误契约断言。
- `test_compose` / `test_render` / `test_search` / `test_golden`：渲染层拆为 `presentation/{composer,page_data,inline_media,renderer}`，页面输出与 v7 逐字节一致；golden 两个真实哈希（HTML `6237cc60…`、DATA `78be9709…`）由 `tests/contract/test_golden_and_assets.py` 直接锁定。
- `test_database` / `test_paths_lock` / `test_fetch`：拆为 `domain` 纯规则 + `adapters/json_repository` + staging/commit journal；新增 staging 过期、基线陈旧、断点恢复、跨进程锁竞争等 v8 必测场景。
- `test_safe_http` / `test_sources`：网络出口改为 urllib3 适配器，SSRF 策略与钉扎保留；RSS 改 feedparser + defusedxml，仍拒绝 DTD/ENTITY 与超深 XML；来源 fixture 原样复用。
- `test_release`：发布链重写为白名单 + 确定性 ZIP + 严格校验，除旧断言外新增反斜杠/盘符/NUL/重复规范化路径/符号链接/压缩炸弹/尾部数据/压缩比测试。
- `test_docs` / `test_hygiene`：文档改为 v8 命令、agents 使用 `menu`、锁文件与 ADR 随包；卫生测试改为校验分层依赖方向与直接 `import cli_text`。
- 不在清单中的旧内部实现细节（如旧模块私有函数名、旧 CLI 子命令拼写）不再保留，其行为断言已合并进上表对应的新测试；无静默删测。
