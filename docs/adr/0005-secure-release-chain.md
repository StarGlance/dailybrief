# ADR 0005：发布链与 ZIP 安全防护

- 状态：已采纳（v8.0.0）
- 决策：`tools/` 不 import `scripts/`，三条命令职责分离：
  - `build_manifest.py`：生成 `manifest.json`（排序键 `(小写路径, 原路径)`），覆盖 scripts/assets/schemas/references/docs/agents/tools/tests/锁文件与根文档，排除运行时数据与缓存，拒绝符号链接，不列自身；
  - `pack.py`：只读源码、拒绝输出到 skill 根内；扫描拒绝 `config.json`、`database/`、`result/`、`staging/`、`dist/`、`.git/`、`__pycache__`、`.pytest_cache`、`.venv/`、临时/日志/锁文件、符号链接与嵌套 `.git`；要求 manifest 与当前文件完全一致；确定性 ZIP（顶层 `dailybrief/`、固定时间戳 2026-01-01、0644/0755、全局排序、ZIP_DEFLATED level 9）；
  - `verify_release.py`：校验存在与 SHA-256、EOCD（拒注释/尾部数据）、CRC、条目数与大小上限、单文件/总解压上限与压缩比（压缩炸弹）、排序、重复条目与重复规范化路径、`dailybrief/` 前缀、绝对路径/`..`/反斜杠/盘符/NUL/`.`/空段、禁用目录与后缀、符号链接/非常规条目、固定时间戳、`VERSION` 与 manifest 版本/tag、manifest 排序/文件集合/逐文件 SHA-256/字节数；失败退出 1。
- 后果：发布物可复现、可审计、可被第三方离线校验；`config.json`、个人数据、数据库、结果、日志、缓存或密钥不会入包。tag/push/Release 仅在用户明确要求时执行。
