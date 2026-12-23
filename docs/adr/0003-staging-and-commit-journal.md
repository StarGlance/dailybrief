# ADR 0003：staging 管线、基线与可恢复提交

- 状态：已采纳（v8.0.0）
- 决策：把抓取与数据库写入解耦为 `database/staging/<run_id>/`：
  1. `web-read` 写 `meta.json`（配置 sha256、store baseline、日期、轮转游标、保留天数、`gate_epoch`、`selection_mode`、`expires_at`）与 `web.json`；`--stdout` 使用同一抓取/校验逻辑但不创建 run、不写 staging；
  2. `diff` 校验 TTL（30 分钟）与基线，写 `diff.json`（NEW、漂移、planned snapshot 与 overwrite）；
  3. `grab` 写 `batch.json` 与 `media/`（封面/头像规范化，不持全局写锁）；
  4. `update` 在一个锁内生成 `commit.json`（`prepared → applying → data_committed → committed`）并提交：媒体先落盘、再快照、再 `_state.json`、再保留期清理与封面 GC，每步写 `applied`。
- 幂等与恢复：已 `committed` 再调返回 `already_committed=true`；中断后对同一 run 重跑 `update` 按 `applied` 续作，不重复追加；`prepared` 阶段恢复前再次校验基线，配置/数据库变化返回 `E_RUN_STALE`；过期返回 `E_RUN_EXPIRED`；`cleanup --apply` 不删除有未完成 journal 的 run。
- 冲突保护：快照路径规划必须与数据库现状一致（否则 `E_RUN_STALE`）；目标已存在相同哈希则跳过；仅在 journal 标记 `overwrite` 且指纹一致时允许覆盖；媒体文件名内容寻址（40 hex），目标不同内容即拒绝。
- 后果：没有 SQLite 也能得到可验证的恢复语义；证据保留、失败可定位、渲染只读已提交快照。8.0.0 不引入 SQLite 索引，留给后续版本。
