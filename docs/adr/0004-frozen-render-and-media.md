# ADR 0004：渲染输出与媒体语义冻结

- 状态：已采纳（v8.0.0）
- 决策：`assets/template/*` 与 `presentation/*` 的输出与 v7.0.1 逐字节一致；`tests/contract/test_golden_and_assets.py` 锁定固定资产列表与两个真实 golden 哈希（日期页 HTML、内联 DATA）。`presentation` 拆为 `composer`（区块顺序、三态新鲜度、NEW）、`page_data`（内联 JSON 紧凑载荷）、`inline_media`（缩略图规划、单张/整期预算、同名去重、失败回退）与 `renderer`（单文件页面、模板单遍替换、`json_for_script`、CSP、UTF-8 BOM）。`render --run` 只接受已提交 run；`render --date/--latest` 只读已提交快照；不联网、不依赖 SQLite。
- 后果：页面与交互的任何视觉变化都必须显式更新 golden 并在 CHANGELOG 记录；媒体预算与退化规则独立可测，Pillow 有/无两条路径均保持功能完整。
