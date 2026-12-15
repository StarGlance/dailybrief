# DailyBrief 7.0.0-beta.2 审查与问题总汇（两轮 review + 回应 + 台账）

> 审查对象：dailybrief-7.0.0-beta.2.zip（sha256 0c241849df1a7d59ac612ad853655ea0500ff104de19b22cbe7ace7a1a091105，34 个生产文件 + manifest.json）
> 记录日期：2026-12-14。本轮只做汇总与记账，未修改 dailybrief/ 代码与已发布 zip（zip 哈希与 manifest 保持 beta.2 原样）。

---

## 一、两轮 review 概览

### 1.1 第一轮：40 条审查意见

审查者通读 35 个文件并做了行为级复验，给出 40 条（分九类：架构与设计、触发与路由、提示词工程、健壮性与错误处理、性能与成本、安全与边界、可读性与可维护性、文档与示例、用户体验、宣传与功能一致性）。审查者同时确认了三处做得对的地方：manifest 34 个文件 sha256 全通过、SKILL.md 内嵌菜单与 menu.md 逐字节一致、--json 任意位置可用。

我方第一轮判定结果：

| 判定 | 数量 | 编号 |
|---|---|---|
| 成立（含实测确认） | 22 | 7, 11, 12, 13, 14, 15, 16, 17, 21, 22, 26, 27, 28, 30, 31, 32, 34, 35, 36, 37, 38, 40 |
| 部分成立 | 15 | 1, 2, 3, 4, 5, 6, 10, 18, 19, 23, 24, 25, 29, 33, 39 |
| 可反驳 / 既定设计 | 3 | 8, 9, 20 |

审查者点名的 6 条硬伤：#7、#15、#22、#30、#34 全部确认；#1 部分反驳（完整性校验与 pack 不受运行期文件影响；只读安装位置不可写属实）。

第一轮实测复验（临时副本 + PYTHONDONTWRITEBYTECODE=1，未污染技能目录）：

| 条目 | 实测输出 |
|---|---|
| #7 | config.choose(cfg, 0) → ConfigError：菜单编号：必须是 1–8 |
| #12 | with_retry 对 FetchError 调用 3 次（被误重试） |
| #15 | search._entry_payload 遇 published_at = "not-a-date" 抛 TimeError（ValueError 子类） |
| #22 | 9KB 注释 + DOCTYPE/ENTITY 的 feed 通过 rss.validate_feed，ElementTree 把实体展开为 "lol" |
| #33 | 含空格路径下 cron = cd C:\...\Doubao chats\dailybrief && ...（无引号） |
| #34 | cli._fetch_text 不输出 summary.errors，「超过单次上限」在文本输出不可见 |

### 1.2 第二轮：审查者回应

**认账 3 处：**

| 条目 | 审查者结论 |
|---|---|
| #1 | 反驳成立：doctor._manifest_problems 只哈希 manifest 清单内文件，「永远不干净」说重了，收回；保留「只读安装位置不可写 + 无迁出配置」两条真伤 |
| #39 | 反驳成立：CHANGELOG 原文只宣称「扫描一次」，字面没吹解析；降级为「读者可能外推」，P2 补口径处置正确 |
| #20 / #24 / #25 | 反驳成立：identity 防解压炸弹、database 属本地信任域、doctor 保持离线定位——三条取舍成立，性能建议降为 P2 |

**挑战 2 处（需复核）：**

1. **#6**：审查者称「当前部署环境的技能目录里明晃晃挂着 news-summary（用户级技能，描述为……）」，「部分成立」应升级为「成立（本机）」，P1「发布说明提醒」应升级为「默认收窄触发词 + README 写明二选一」。
2. **#3 / #4**：审查者指出我用 tests/test_docs.py 当「有人看守」的证据，而 tests 不在发布 zip 里（正是 #30 的内容）——拿未交付产物为交付质量辩护属循环论证；包内用户拿到的 doctor 就是没看守。落地 #30 修法 (b) 后这两条反驳才真正成立；建议 #30 提到 P0 第一位。

**给 beta.3 的 7 条建议：**

1. P0 执行顺序：#30 → #22/38 → #15/29 → #12 → #34 → #7（先让 tests 有宿主，其余 P0 的回归用例才有地方落）。
2. 已知限制合并为单一清单：以 CHANGELOG「已知限制」为唯一清单，其余文档只留指针（目前 30 关注上限在 manual、gzip 取舍没写、B 站非官方接口、热榜链接语义、skill 目录需可写、首次门禁 UX 散在四处）。
3. README 版本行直接删，写「见 VERSION」——比给 doctor 加第 7 处检查便宜，还消灭第 6 份副本。
4. 回应文档进 repo 的 docs/ 并随版本走，让台账有版本化的家。
5. 建「移植不变量清单」（6.3.0 有、7.0 必须保留的行为），逐条挂测试。
6. 把 #20 的 identity 取舍补进 design-notes.md（含重审条件：何时值得上 gzip）。
7. 给 beta.3 定里程碑，每条挂测试 ID，验收按 ID 销账。

### 1.3 第二轮复核结论（本轮）

**#6 复核：本机未发现 news-summary 安装证据，维持「部分成立」，但 P1 措施照做。**

核查证据（只读）：

- 运行中数据目录 D:\McodeData\.minimax\skills 下只有 unblur 一个技能（unblur/SKILL.md 及其 references、LICENSE 等）。
- skill-hub.json 中检索 news-summary：0 处命中（hub 仅登记 unblur）。
- D:\McodeData\.minimax\plugins 下无任何名称含 news-summary 的条目。
- 本会话系统提示注入的 available_skills 目录里，本地安装技能只有 unblur，没有 news-summary，也没有 dailybrief。
- 在 .minimax 下 glob「**/news-summary/SKILL.md」命中的全部是 sessions\<会话id>\workspace\... 的会话工作区副本（含旧版本 v6.0.2/v6.3.0 等构建目录），不是技能安装目录。
- 常见用户级技能目录（~/.mavis/skills、~/.mcode/skills、%APPDATA%/mavis/skills、~/.claude/skills）均不存在。

结论：#6 的触发词重叠风险客观存在（两个技能的描述确实共享「日报/早报/热点/UP/RSS」），但「本机已安装 news-summary 导致路由器二选一」在本机部署中没有证据；审查者若在其环境看到安装，需以该环境的 skills 目录或 skill-hub 为证。处置：**判定维持「部分成立」**，但采纳其措施方向——P1 里按「默认收窄泛化触发词 + README/发布说明写明与 news-summary 二选一（迁移后停用旧技能）」执行，不依赖本机现状。

**#3 / #4 复核：接受「循环论证」的批评，升级为「成立（交付视角）」。**

- 事实：发布 zip 只含 manifest 34 文件 + manifest.json，不含 tests/ 与 tools/；test_docs.py 的菜单逐行断言、版本一致断言都只在源码仓库/CI 生效。
- 对发布包使用者而言，doctor._check_menu 只查 menu.md 是否存在（doctor.py:206），README 版本行无人校验，确实「没人看守」。
- 处置：#3、#4 的最终判定改为「成立（交付视角）；源码仓库与 CI 由 test_docs 看守」；落地 #30（pack 恢复 tests/tools 白名单前缀）后，源码测试与发布包一致，两条反驳才完整成立。在台账中标注依赖关系：#3、#4 的关闭以 #30 完成为前提。

**7 条建议处置：全部采纳，写入下方台账与执行顺序。**

- 建议 1：P0 顺序调整为 #30 → #22/38 → #15/29 → #12 → #34 → #7。
- 建议 2：新增「已知限制单一清单」条目（P1 文档）。
- 建议 3：README 版本行删除，写「见 VERSION」（P1，替代给 doctor 加第 7 处检查）。
- 建议 4：beta.3 把本台账移入仓库 docs/ 并随包发布（依赖 #30 的打包前缀调整）。
- 建议 5：新增「移植不变量清单」初稿（见 §五），beta.3 逐条挂测试。
- 建议 6：#20 的 identity 取舍写入 references/design-notes.md（P1 文档）。
- 建议 7：beta.3 里程碑与测试 ID 见 §四。

---

## 二、40 条问题总表（判定 · 依据 · 处置）

判定说明：成立 = 确认成立并修；部分成立 = 部分事实/部分被反驳，保留成立部分；可反驳 = 属既定设计或与确认方案一致，不修（登记为已知取舍）。优先级：P0 上架前必修；P1 下个迭代；P2 低优先/可选。

| # | 判定 | 问题摘要 | 依据 / 位置 | 处置（优先级） |
|---|---|---|---|---|
| 1 | 部分成立 | 运行期数据写入 skill 目录、无迁出配置 | paths.py:3；只读安装位置写入失败 | 反驳「完整性校验被污染」（doctor 只哈希 manifest 文件、pack 白名单排除运行期文件）；保留「只读安装不可写」为已知限制；DAILYBRIEF_HOME 列入 P2；文档注明 skill 目录需可写 |
| 2 | 部分成立 | limits 宣称唯一预算源但常量分散 | limits.py:1；safe_http.py:19-21；config.py:43-46,196,491；models.py:16-19 | 反驳 safe_http 冻结与 models 字段上限的合理性；P1 改 limits docstring 措辞；3650 提为常量只留一处 |
| 3 | 成立（交付视角） | 菜单双源，doctor 只查存在不查内容 | SKILL.md 内嵌；doctor.py:206；tests 不在 zip 内 | 源码侧由 test_docs:31 看守；发布包侧无看守。P1：doctor 比对两份菜单或删内嵌副本（连带 #10）；依赖 #30 关闭 |
| 4 | 成立（交付视角） | 版本号 6 份，README 第 6 份无人检查 | README.md:5；doctor.py:67-92 只查 3 处 + VERSION | P1：采纳第二轮建议 3，README 删版本行改写「见 VERSION」（同时消除第 6 份） |
| 5 | 部分成立 | openai.yaml 与 doubao.yaml 逐字节相同 | agents/*.yaml 451 字节、sha256 相同 | 反驳「假适配」定性（两宿主文件名约定、接口元数据与宿主无关）；P2 加漂移断言或同源注释 |
| 6 | 部分成立（本机未装 news-summary） | 触发词与 news-summary 重叠、隐式调用开启 | SKILL.md:4；agents/*.yaml:7 | 第二轮复核本机无安装证据（见 §1.3）；共存风险成立，P1 仍收窄泛化触发词 + README/发布说明写明二选一；是否关隐式调用待用户定 |
| 7 | 成立（实测） | 菜单写「回 0 展开全部」但 choose(0) 报错 | references/menu.md:23；SKILL.md:45；config.choose | P0：choose 接受 0 作为 8 的别名，或改文案为「回 8 展开全部」；补测试 |
| 8 | 可反驳（既定设计） | 强制门禁拦下明确首指令 | SKILL 的 STOP 协议；方案保留首次强制门禁 | 不修；登记为已知 UX 取舍（属需求变更才改） |
| 9 | 可反驳（与方案一致） | 菜单第 5 项「全量生成」无批量构建命令 | 方案 §6.3 与 SKILL 映射：全量生成 = search --refresh | 功能不缺；P2 措辞改「全量刷新搜索页」消除歧义 |
| 10 | 部分成立（方案要求） | 同一份菜单在上下文出现三遍 | SKILL.md 内嵌副本 + menu.md + 实际输出 | 反驳「精心的浪费」：内嵌是方案验收项且被 test_docs 依赖；P2 可删内嵌副本并改测试（与 #3 一并处理） |
| 11 | 成立 | SKILL 速查表漏 edit person enable/disable | SKILL.md 速查；cli.py argparse 与 config.set_person_enabled 已实现；manual.md 有 disable | P1：SKILL 速查补 enable/disable 两行（需重建 manifest） |
| 12 | 成立（实测 3 次） | FetchError（非法 JSON/结构）被当瞬时错误重试 | fetch.py with_retry 通用 except Exception；6.3.0 原有 except FetchError: raise 移植时漏掉 | P0：with_retry 增加 except FetchError: raise（或标 retryable=False）；补「只调用 1 次」测试 |
| 13 | 成立（潜伏） | 304 空 body 落到「响应不是合法 JSON」并被重试 | safe_http.py:213 提前返回 304；get() 只处理 301–308 | 缓解事实：v7 不发条件请求，合规服务器不返 304；P1 仍修：304 抛不可重试 HttpStatusError（需解冻 safe_http 一行） |
| 14 | 成立 | 报错指引开启不存在的「安全.允许HTTP」 | safe_http.py:93；config.py 无此键；design-notes.md HTTP 永禁 | P1：文案改「该地址不是 https，不受支持」（与 #37 一并） |
| 15 | 成立（实测） | 坏 published_at 触发 TimeError 裸 traceback | search.py:47；cli.py:637 捕获元组缺 TimeError；_build_payload 只捕 SearchError/PathError | P0：search 改用 parse_iso 兜底或捕获 TimeError 用 0；cli 捕获表补 TimeError（并入 #29）；补回归测试 |
| 16 | 成立 | prune 删除失败仍计入「已删除」 | database.py:397-399,421-423 ignore_errors=True；gc_covers 吞 OSError | P1：收集 failed 列表并如实汇报，先删后记或记录失败原因 |
| 17 | 成立 | entry 写 config 不上锁，与 edit 存在丢更新竞态 | cli.cmd_entry 未走 _locked；cmd_edit/fetch 持锁 | P2：cmd_entry 的 mark_only/choose 包进 _locked；补锁竞争用例 |
| 18 | 部分成立 | 只优化了扫描没优化解析，同快照一次 build 解析 2–3 遍 | compose 当期+历史、search 近 30 天全部重新 load | 反驳「宣传口径」：CHANGELOG 字面只宣称扫描一次；P1 加 (path,mtime,size) 解析缓存，compose/search 共用；同路径基线用 index 行比较避免二次 load |
| 19 | 成立（优化项） | NEW 为 2 条展示项解析全史 | compose.py:106 history_keys 全量过史 | 保留期封顶 30 天；持久化 seen 集合到 _state.json 属状态契约变更；P2 可选（增量更新 seen ids/urls + doctor 校验） |
| 20 | 可反驳（既定安全取舍） | Accept-Encoding: identity 拒 gzip | safe_http.py:180 | identity 保证 MAX_BYTES 传输与解析一致、防解压炸弹，冻结安全层刻意选择；P1 把该取舍及重审条件写入 design-notes；P2 可选 gzip + 解压上限 |
| 21 | 成立 | 搜索页每次 build 无条件重写（内容未变也重写） | cli._build_payload 总调 search.refresh；write_search_page 无内容比较 | P1：替换前比较 data.js/index.html 字节，相同则跳过 |
| 22 | 成立（实测，安全） | RSS 实体防御只看前 8KB，深度检查在解析后，实体可展开 | rss.py:80；实测 9KB 注释绕过且实体展开为 lol | P0（安全）：解析前全文大小写无关拒 <!DOCTYPE 与 <!ENTITY（2MB 内全文扫描）；保留深度检查为第二道；SECURITY.md 同步；补绕过用例 |
| 23 | 部分成立 | CSP 含 unsafe-inline，日期页内联数据脚本 | page.html:6；search.html:6；SECURITY.md:23 | 反驳：SECURITY 的 CSP 声明是「限制资源来源、不加载外部脚本/样式/图片」，成立；XSS 主防线是转义与 textContent；P1 日期页改 page data.js 后收紧 script-src（需 file:// 浏览器复测） |
| 24 | 部分成立 | 读侧全信 database，from_dict 硬转，javascript: 可进 href | Item.from_dict；search.js link.href = item.u | 反驳：database 属本地信任域（能改它也能改模板与 JS）；design-notes 只说撤销 schema 校验；P2 读侧最小守卫：url 走 safe_url、时间走 parse_iso |
| 25 | 部分成立 | 非官方 B 站接口未披露；doctor 无连通性检查 | bilibili.py 硬编码公开接口与移动 UA；CHANGELOG 已知限制未提 | 反驳：doctor 离线自检定位（方案与测试不联网），不加联网探测；单源失败在 fetch 输出按对象报错；P1 在 CHANGELOG 已知限制/SKILL 边界披露接口非官方、可能因风控失效 |
| 26 | 成立（轻微） | hdslb.com Referer 特例写在 fetch 层 | fetch.py:177 | P2：下沉为 sources/bilibili.py 的 cover_headers(url)；fetch 是唯一网络层，仍需在此调用 |
| 27 | 成立 | compose.py:49 四引号 docstring | compose.py:49 | P2：改为「没有更新 = 昨日最新快照 id 集合相同」 |
| 28 | 成立 | paths.py:154 函数内 import datetime | paths.py:154 | P2：提到模块顶部 |
| 29 | 部分成立 | cli 九类异常白名单漏 TimeError | cli.py:637 | 反驳：白名单刻意不吞未知异常；P0 并入 #15：补 TimeError（及 OSError 等）或引入统一 AppError；--json 下未知异常也结构化 |
| 30 | 成立（P0 第一位） | zip 不含 tests/tools，README/manual/CHANGELOG 却指示运行它们 | zip 仅 manifest 34 + manifest.json；README 测试节；manual.md:94；CHANGELOG | P0（排第一）：二选一——(a) 文档标注「仅源码仓库可用」；(b) 推荐：pack 恢复 tests/、tools/ 白名单前缀并同步 verify_release（beta.1 zip 即如此），manifest 文件数不变；完成后 #3/#4 的测试看守才随包生效 |
| 31 | 成立 | README 目录把 config.json 列为产品文件，zip 无，maintain 说不含 | README.md:50；maintain.md:54 | P2：README 标注「运行后生成」 |
| 32 | 成立 | 文本输出硬编码 python3，Windows 可能不存在 | cli.py:185；manual.md:5 写 Windows 用 python | P2：按平台输出或统一为「python」 |
| 33 | 部分成立 | 定时示例在带空格路径下失效 | cli.py:470-474 | cron 实测未加引号必坏（P1：shlex.quote 包裹 cd 路径）；schtasks 输出带转义引号但未在真实任务计划服务实测（登记未验证；空格路径加 cmd /c 包装或提示） |
| 34 | 成立（实测） | MAX_PEOPLE=200 但 fetch 只抓前 30，后 170 个永久饿死且文本无提示 | config.py:45；fetch.py:339,342；cli._fetch_text 不打印 summary.errors | P0：(a) _state.json 存抓取游标轮转，或 (b) MAX_PEOPLE 降为 30 并在 add 拒绝；同时文本输出补 summary.errors、add 超限即警告 |
| 35 | 成立（改进项） | 无 fetch --subject，单源排障只能全量重抓 | cli.py 命令表 | P2：加 fetch --subject（按身份键/UID 过滤目标），保留 --dry-run |
| 36 | 成立 | 页头「12 条」（去重）与页内搜索「共 14 条」（卡片数含多分区重复与热榜）口径不一 | compose.py totals；assets/template/app.js | P1：统一为页面卡片数，或两处分别标注口径 |
| 37 | 成立（轻微） | 错误信息截断 [:200]/[:120] 不可执行 | fetch.py:133,157,216 | P1：并入 #14；错误保留关键原因，放宽或对象化 |
| 38 | 成立（同 #22，安全） | SECURITY.md 对 RSS 防线的承诺超出实现 | SECURITY.md:27 vs rss.py:80 | P0：随 #22 修代码后按真实行为改写 SECURITY.md:27，补回归测试 |
| 39 | 部分成立 | CHANGELOG 性能措辞可能被外推为「性能全修」 | CHANGELOG.md:19 只写「只扫描一次 database/」 | 第二轮审查者已认账反驳成立；P2 随 #18 解析缓存落地后补一句解析口径 |
| 40 | 成立 | 抖音热榜链接实为抖音搜索页，文档未披露 | douyin_hot.py 注释与实现；SKILL 边界与 CHANGELOG 未提 | P2：SKILL 边界补「热榜条目链接为抖音搜索页（接口只返回词条）」 |

统计（第二轮修订后）：成立 24（原 22 + #3、#4 升级）；部分成立 13（原 15 减 #3、#4）；可反驳/既定设计 3（#8、#9、#20）。

---

## 三、问题总台账（按 beta.3 执行顺序）

### P0（上架前必修，按执行顺序）

| 顺序 | 编号 | 问题 | 修复方向 | 目标测试 ID（建议） |
|---|---|---|---|---|
| 1 | 30 | zip 不含 tests/tools，文档却指示运行它们；并导致 #3/#4 的测试看守不随包 | pack 恢复 tests/、tools/ 白名单前缀并同步 verify_release；或文档注明仅仓库；同时把本台账移入仓库 docs/（第二轮建议 4） | test_release.test_pack_includes_tests_and_tools；test_release.test_verify_allows_tests_and_tools |
| 2 | 22 / 38 | RSS DTD 检查只看 8KB、深度检查在解析后、实体可展开 | 全文拒 <!DOCTYPE 与 <!ENTITY 后再 parse；SECURITY.md 同步改；补 9KB 注释绕过用例 | test_sources.test_rss_rejects_doctype_after_long_comment；test_sources.test_rss_rejects_entity_after_long_comment |
| 3 | 15 / 29 | 坏 published_at 触发 TimeError 裸 traceback | search 读侧 parse_iso 兜底；cli 捕获 TimeError/ValueError/OSError 或统一 AppError；--json 下也结构化 | test_search.test_bad_timestamp_does_not_crash；test_cli.test_bad_timestamp_returns_json_error |
| 4 | 12 | FetchError 被重试 3 次 | with_retry 增加 except FetchError: raise；或 FetchError 标 retryable=False | test_fetch.test_fetch_error_is_not_retried |
| 5 | 34 | 第 31 个起关注永久饿死且文本无提示 | 轮转游标写入 _state.json，或 MAX_PEOPLE=30 且 add 拒绝；_fetch_text 打印 summary.errors；add 超限警告 | test_fetch.test_over_limit_message_visible；test_fetch.test_follow_rotation（或 test_config.test_people_cap） |
| 6 | 7 | 菜单写「回 0」但 choose(0) 报错 | choose 接受 0 作为 8 的别名，或改 menu.md 与 SKILL 文案；补测试 | test_config.test_choose_zero_is_expand_all；test_entry_gate 同步 |

### P1（下个迭代，正确性 / 安全 / 体验）

| 编号 | 问题 | 修复方向 | 目标测试 ID（建议） |
|---|---|---|---|
| 13 | 304 空 body 落到 JSON 错误并重试 | safe_http 将 304 归为不可重试 HttpStatusError（解冻一行） | test_safe_http.test_304_is_not_success |
| 14 / 37 | 报错指向不存在的 安全.允许HTTP；错误截断 | 改文案；错误保留关键原因 | test_safe_http.test_http_error_message_no_dead_switch |
| 16 | prune/gc 失败仍计为已删 | 收集 failed 列表并如实输出 | test_database.test_prune_reports_failures |
| 23 | CSP unsafe-inline；日期页内联数据脚本 | 日期页改 page data.js 后收紧 script-src；浏览器 file:// 复测 | test_render.test_page_has_no_inline_script |
| 36 | 页头 12 条 vs 搜索计数 14 条 | 统一口径或分别标注 | test_render.test_counts_consistent |
| 33 | cron 示例未给含空格路径加引号；schtasks 未实测 | shlex.quote；schtasks 空格路径提示或 cmd /c 包装；真实任务计划验证 | test_cli.test_schedule_quotes_root_with_spaces |
| 11 | SKILL 速查漏 enable/disable | 补两行并重建 manifest | test_docs.test_skill_lists_person_enable_disable |
| 21 | 搜索页内容未变仍全量重写 | 比较现有 data.js/index.html 字节，相同则跳过 | test_search.test_unchanged_search_page_not_rewritten |
| 18 | 同一快照一次 build 解析 2–3 遍 | (path, mtime, size) 解析缓存；同路径基线不二次 load | test_e2e.test_build_parses_each_snapshot_once |
| 6 | 触发词与 news-summary 重叠、隐式调用开启；本机未装 news-summary | 收窄泛化触发词；README/发布说明写明与 news-summary 二选一（迁移后停用旧技能） | test_docs.test_trigger_words_do_not_claim_generic_daily_report |
| 4 | README 版本行为第 6 份漏检 | README 删版本行改写「见 VERSION」 | test_docs.test_readme_has_no_hardcoded_version |
| 3 | 菜单双源，doctor 只查存在 | doctor 增加逐字节比对；或删 SKILL 内嵌副本并同步 test_docs（连带 #10） | test_doctor.test_menu_matches_skill_embed |
| 2 | limits 文档过度宣称；3650 两处硬编码 | 改 docstring；3650 提常量 | test_config.test_retention_bound_single_source |
| 25 | 非官方 B 站接口风险未披露 | CHANGELOG 已知限制统一清单 + SKILL 边界披露；不给 doctor 加联网 | test_docs.test_known_limits_listed |
| 建议 2 | 已知限制散落四处 | CHANGELOG「已知限制」成为唯一清单（30 上限、gzip 取舍、B 站非官方接口、热榜链接语义、skill 目录需可写、首次强制门禁、热榜回退标注等），其余文档只留指针 | test_docs.test_known_limits_single_source |
| 建议 6 | #20 identity 取舍只在回应文档 | 写入 references/design-notes.md（含重审条件：何时值得上 gzip） | test_docs.test_design_notes_covers_encoding_tradeoff |
| 建议 5 | 移植漏项无清单 | 建立「移植不变量清单」（见 §五）并逐条挂测试 | 各不变量条目对应既有/新增测试 |

### P2（低优先 / 可选优化）

| 编号 | 问题 | 方向 |
|---|---|---|
| 1 | 只读安装位置不可写、无迁出配置 | 文档注明 skill 目录需可写；DAILYBRIEF_HOME 列入后续版本 |
| 5 | agent yaml 逐字节相同无防漂移 | 加同源断言或注释 |
| 10 | 菜单副本冗余 | 与 #3 一并精简 |
| 17 | entry 写配置无锁 | 包进 _locked |
| 19 | NEW 解析全史 | 持久化 seen 集合（状态契约变更再评估） |
| 20 | 拒 gzip 的性能代价 | 可选 gzip + 解压字节上限 |
| 24 | 读侧全信 database | from_dict 或读取入口做 url/时间最小守卫 |
| 26 | hdslb 特例在 fetch 层 | 下沉到 sources/bilibili.py 的 cover_headers |
| 27 | 四引号 docstring | 修文案 |
| 28 | 函数内 import datetime | 提到模块顶部 |
| 31 | README 把 config.json 当产品文件 | 标注「运行后生成」 |
| 32 | 文本输出硬编码 python3 | 按平台输出或统一 python |
| 35 | 无 fetch --subject | 增加单源过滤参数 |
| 39 | CHANGELOG 性能措辞 | 随解析缓存落地补解析口径 |
| 40 | 热榜链接为搜索页未披露 | SKILL 边界补一句 |
| 9 | 「全量生成」措辞歧义 | 改「全量刷新搜索页」 |

### 可反驳 / 既定设计（不修，登记口径）

| 编号 | 结论 | 口径（写入 design-notes 或文档） |
|---|---|---|
| 1（完整性部分） | 驳回「doctor 面对永远不干净的目录」；只保留只读安装限制 | doctor 只校验 manifest 文件；pack 白名单排除运行期文件 |
| 8 | 强制门禁属确认方案核心要求 | 首次先出菜单并停住；--force + DAILYBRIEF_ALLOW_FORCE=1 为显式逃生门；改动属需求变更 |
| 9 | 菜单第 5 项与方案一致 | 「全量生成」= search --refresh（只重建搜索页，不重建日期页）；仅改措辞（P2） |
| 20 | identity 拒 gzip 为安全取舍 | 传输字节与解析字节一致、防解压炸弹；重审条件与可选 gzip 方案写入 design-notes |
| 24 | database 属本地信任域 | 能改本地数据者也能改模板与 JS；读侧最小守卫仍列为 P2 加固 |
| 25（doctor 部分） | doctor 保持离线 | 自检不联网、不依赖外网；连通性由 fetch 单源报错承担 |

---

## 四、beta.3 里程碑与验收

| 里程碑 | 范围 | 验收（按测试 ID 销账） |
|---|---|---|
| M1 发布链与安全 | #30（含 docs/ 台账随包、pack 允许 tests/tools 前缀）、#22/#38 | test_release.* 新增 2 条、test_sources 新增 2 条；解压 zip 后 doctor 仍全绿；zip 内 tests/tools 可用 |
| M2 健壮性 | #15/#29、#12、#34、#7 | 对应 P0 测试 6 条全绿；坏时间戳 build 不再 traceback；超限提示可见或轮转生效；choose(0) 通过 |
| M3 正确性与体验 | P1 全部（#13、#14/#37、#16、#23、#36、#33、#11、#21、#18、#6、#4、#3、#2、#25、建议 2/6/5） | 对应 P1 测试全绿；浏览器 file:// 复测 CSP 收紧后的样式、脚本与搜索 |
| M4 收尾 | P2 全量、文档统一、版本升 7.0.0-beta.3、manifest 重建、pack + verify、浏览器冒烟 | unittest discover 全绿；doctor 全绿；verify_release 通过；完整台账全部有状态（已修 / 已登记取舍 / 未验证） |

依赖关系：#3、#4 的关闭依赖 #30；#37 与 #14 合并；#29 与 #15 合并；#18 与 #39 联动；建议 4（台账进 repo docs/）随 #30 一起落地。

---

## 五、移植不变量清单（初稿，6.3.0 有、7.0 必须保留，逐条挂测试）

| 编号 | 不变量 | 来源（6.3.0） | 对应测试（目标） |
|---|---|---|---|
| I1 | 永久性失败（FetchError：非法 JSON、响应结构不符、非图片）不得重试 | 旧 fetch.with_retry 的 except FetchError: raise | test_fetch.test_fetch_error_is_not_retried（#12） |
| I2 | 304 不得按成功空响应处理，也不得重试 | 旧 Fetcher 的 304 → 缓存分支 | test_safe_http.test_304_is_not_success（#13） |
| I3 | safe_http 规则：默认 HTTPS、仅 80/443、拒私网/回环/元数据、拒 URL 凭据、DNS 全量公网校验与钉扎、重定向逐跳复验且最多 3 次、响应 8MB 上限 | 6.3.0 safe_http | test_safe_http（既有 9 条） |
| I4 | 原子写（临时文件 + fsync + os.replace）与 OS 级单写者文件锁 | 6.3.0 paths | test_paths_lock（既有 7 条） |
| I5 | RSS 拒 DOCTYPE/ENTITY（须覆盖全文而非前 8KB）与过深 XML | 6.3.0 rss | test_sources 新增 2 条（#22） |
| I6 | 配置严格校验：坏值指明字段、不静默重置、不覆盖原文件 | 6.3.0 config | test_config（既有 17 条） |
| I7 | 首次门禁三态与菜单 1–8（含 0 展开全部） | 6.3.0 entry | test_entry_gate（既有 6 条）+ #7 新增 |
| I8 | 抓取失败不写快照、不影响其他对象、错误只在输出 | 6.3.0 compose/store | test_fetch.test_failure_writes_nothing_for_that_subject |
| I9 | 封面魔数校验、单张/单期上限、失败退文字卡 | 6.3.0 images | test_fetch.test_broken_image_is_skipped_not_fatal；test_render.test_cover_budget_degrades_to_text_cards |
| I10 | 发布包白名单 + 拒绝扫描（config、运行期数据、链接、缓存、临时文件） | 6.3.0 pack | test_release（既有 13 条） |
| I11 | 输出的本地化与安全：HTML 转义、JSON 嵌入转义 < > & U+2028/2029、无外链资源 | 6.3.0 render | test_render.test_page_is_offline_and_complete；test_search.test_script_tag_is_escaped |
| I12 | 菜单与文档一致、版本串一致由测试看守并随包发布 | 6.3.0 test_docs | test_docs（既有）+ #30 后随包生效 |

---

## 六、未验证与说明

- #33 的 schtasks 示例仅确认生成字符串带转义引号，未在真实 Windows 任务计划服务中注册执行。
- 第二轮的 #6 结论以本机部署为限：本机 skills 目录、skill-hub.json、plugins 与系统 available_skills 均无 news-summary；若审查者所在环境确有安装，需以其环境路径为证；触发词收窄与二选一说明仍列入 P1。
- CI 六个 job 与 Python 3.8 运行时仍未实跑（本地非 git 仓库；本机仅 3.12 / 3.14）。
- 本轮仅产出本汇总文档，未修改 dailybrief/ 内文件与 dailybrief-7.0.0-beta.2.zip（sha256 0c241849df1a7d59ac612ad853655ea0500ff104de19b22cbe7ace7a1a091105 不变）。
