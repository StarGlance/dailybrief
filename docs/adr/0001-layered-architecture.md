# ADR 0001：分层架构与依赖方向

- 状态：已采纳（v8.0.0）
- 背景：v7 以单文件脚本（cli / commands / fetch / render / database / config / search 等）组织，行为契约清晰但模块边界靠约定维持；v8 要求在不改变产品行为与页面字节的前提下，把契约、恢复与可验证性显式化。
- 决策：采用 `shared / domain / ports / adapters / presentation / usecases / commands` 分层，依赖单向：
  - `domain` 纯规则（identity、models、config_rules、snapshot_rules、diff_rules、rotation、gate、state、errors），只依赖 `shared`，不碰文件/网络/时间环境。
  - `ports` 定义协议（Clock、HttpClient、Repository、Staging、MediaProcessor），`adapters` 实现协议并持有全部 I/O 与第三方库调用。
  - `usecases` 编排流程（web_read、compute_diff、grab_media、commit_update、render_issue、refresh_search、inspect_data、maintain_data、run_today），只依赖 domain/ports；`presentation` 只读数据生成页面，不联网、不写库。
  - `commands` 是 Click 薄壳；`cli.py` 唯一入口；`bootstrap.py` 装配 `AppContext`；`cli_text.py` 只接数据与常量。
- 后果：测试可按层替换接缝（FakeHttp、FakeClock、临时 skill 副本）；依赖方向由 `tests/contract/test_docs_and_hygiene.py` 静态看守。模块数增加，但薄层职责单一，新增来源/适配器无需改动渲染。
