# 安全说明（v8.0.0）

## 网络出口（urllib3 唯一出口、HTTPS-only）

- 所有请求经 `scripts/adapters/http_urllib3.py` 与 `scripts/adapters/ssrf_policy.py`：仅 HTTPS/443（明文 http 与 80 端口一律拒绝，无 allow_http 分支）；URL 不带用户名/密码；拒绝私网、回环、链路本地、组播、保留地址与云元数据地址。
- 解析后对全部地址做公网校验并**钉扎 IP**（`resolve_and_pin`），每跳显式 Host 保留原域名，IPv6 字面量在 URL/Host 中保留 `[]`，TLS 保留 SNI 与系统证书校验；重定向最多 3 次且每跳重新校验解析与钉扎，跨源采用白名单，仅保留 User-Agent / Accept / Accept-Encoding / Connection，自定义凭据头一律不带出；每请求有绝对截止时间（deadline）与响应字节上限 8 MB；固定 `Accept-Encoding: identity`，不实现 gzip/br 解码，避免解压炸弹并让字节上限精确生效。
- 重试统一走 `scripts/adapters/retry_tenacity.py`：只对瞬时错误及 429/500/502/503/504 重试；`Retry-After` 支持数字秒与标准 HTTP-date，等待仍受 6 秒退避上限及总 deadline 约束；其他 4xx/策略/SSRF 永久错误不重试。
- 来源适配器只负责请求形状与解析；封面/头像 URL 统一经 `https_url`/`safe_url` 校验；下载失败只影响单个对象，不写快照、不进页面。
- 抓取/下载阶段不持有全局写锁；写配置、提交与清理在 `filelock` 跨进程锁内完成，锁超时返回 `E_BUSY`。

## RSS / XML 解析边界

- 使用 `feedparser` + `defusedxml`（`adapters/feed_secure.py`）：对响应全文（非仅前 8 KB）拒绝含 `DOCTYPE` 或 `ENTITY` 的文档，避免实体扩展/外部实体攻击；feedparser 只接收 defusedxml 已验证树的规范化字节，不再读取原始 XML。
- 解析后限制 XML 深度 ≤64、单源条数 ≤100、响应上限 2 MB；不合规订阅按来源失败处理，不影响其他来源。

## 图片与媒体

- 不下载可执行文件；封面/头像只接受 jpeg/png/webp，并以**字节魔数**为准（不采信服务端 Content-Type），内联侧同样先验魔数。
- Pillow（可选）负责 `Image.open(...).verify()` 后的重编码：封面 480×270、头像 96×96（JPEG q74），并限制像素数与单张字节（下载侧封面 1 MB、头像 256 KB；内联侧封面 ≤72 KB、头像 ≤18 KB、单期最多 60 张、整期图片 ≤900 KB、页面 ≤4 MB）。像素/字节超限或解码失败时回退文字卡或首字，不阻塞主流程。
- 缺 Pillow 时跳过重编码、仅按字节预算与魔数校验内联，功能完整。

## 不碰与本地数据

- 不登录、不用 Cookie、不带账号凭据；不抓付费内容、不绕访问控制。
- `database/` 存规范化 JSON 与 sha1 命名的封面/头像（`covers/`），默认保留 30 天并回收无引用文件；标题/摘要写入前剔除双向控制与零宽字符（U+200B–U+200F、U+202A–U+202E、U+2066–U+2069、U+FEFF），防视觉欺骗。
- 所有写入先过 `jsonschema`（draft 2020-12）校验：config、snapshot、state、staging-run、web-read、diff、media-batch、commit-journal、cache 共 9 份 Schema；`rfc3339-validator` 及其 `six` 传递依赖纳入哈希锁，缺少 date-time checker 会明确报错而不是静默放行。路径统一经 `shared/paths.py` 校验（日期、run_id、媒体名 40 hex、路径越界与符号链接拒绝）。

## Staging、锁与 commit journal

- `database/staging/<run_id>/` 仅存临时数据，TTL 30 分钟；meta 同时记录 `gate_epoch`、`selection_mode` 与 `expires_at`，损坏时间戳按异常处理而非当作新 run。`update` 在首次提交和 prepared 恢复前复核门禁 epoch；已进入 applying 的恢复不被新门禁卡住。commit journal 按 `prepared → applying → data_committed → committed` 幂等提交，每次中断都可从已记录进度续作且不重复追加；任何未完成 journal 的 run 都不会被 `cleanup` 删除。
- 锁采用 filelock（跨进程），超时短、不覆盖长网络操作；`--json` 错误输出到 stdout，诊断写 stderr，默认不泄露 traceback（`--debug` 才显示）。

## 页面与发布

- 页面仍为单文件内联：CSP `default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'`；模板单遍替换（只扫描模板原文，未登记占位符报错），内联 JSON 经 `json_for_script` 转义 `<`、`>`、`&`、U+2028/2029；`app.js` 只用 `createElement/createTextNode/textContent`，无 `innerHTML`/`eval`/定时器/网络；外链仅 http(s)，跳转仅同目录 `<期>.html`。
- 发布链（`tools/`）：`build_manifest.py` 仅列白名单文件（拒绝符号链接）；`pack.py` 拒绝 `config.json`、`database/`、`result/`、`staging/`、`dist/`、缓存、临时/日志/锁文件、符号链接与陈旧 manifest，输出确定性 ZIP（固定时间戳 2026-01-01、0644/0755、全局排序、UTF-8 文件名）；`verify_release.py` 校验 EOCD（拒绝注释与尾部数据）、CRC、重复条目与重复规范化路径、绝对路径/`..`/反斜杠/盘符/NUL、符号链接条目、单文件与总解压大小、压缩比（压缩炸弹）、manifest 版本/排序/文件集合/逐文件 SHA-256、可选整包 `--sha256` 与 `--tag`，失败退出 1。
- `check` 只检查运行环境，pack/verify 只负责发布，职责分离；只有用户明确要求时才允许 tag、push 或 Release。

## 报告问题

附复现步骤与命令输出（隐去个人订阅地址、`config.json` 中的 UID 与链接），不要在公开渠道贴完整配置。