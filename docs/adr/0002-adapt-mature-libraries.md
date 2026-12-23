# ADR 0002：通用能力只适配成熟开源库

- 状态：已采纳（v8.0.0）
- 决策：CLI 用 click；HTTP 出口用 urllib3（手写 TLS 上下文以保留 SNI、证书校验与 DNS 钉扎，SSRF 策略与逐跳复验由 `adapters/ssrf_policy.py` 执行）；重试用 tenacity（仅瞬时错误、退避、`Retry-After`、总 deadline）；RSS/Atom 用 feedparser + defusedxml（解析前拒绝 DOCTYPE/ENTITY，解析后深度 ≤64、条数 ≤100）；跨进程锁用 filelock；JSON Schema 校验用 jsonschema（9 份 draft 2020-12）；图片用 Pillow（可选：魔数校验、像素/尺寸/字节限制与缩略图重编码）。
- 边界：不在业务层直接散落第三方调用，统一收口在 `adapters/*`；不 fork、不 monkey-patch 库；库默认行为与安全策略冲突时由适配器覆盖（如禁用自动重定向跟随、禁用自动解压、固定 `Accept-Encoding: identity`）。
- 后果：升级依赖只需改适配器与锁文件；离线测试通过 `FakeHttp`/fake media 构造接缝，不依赖真实网络。`check` 会核对依赖可导入；缺 Pillow 时功能完整（跳过重编码，仍按魔数与字节预算内联）。
