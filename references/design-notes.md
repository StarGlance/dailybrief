# 设计备忘（已定取舍）

> 每条：决策 / 理由 / 重审条件；均为有意取舍。以下 14–18 为 v8.0.0 新增取舍，1–13 沿用 v7 冻结决策。

## 14. 分层架构与依赖方向
- 决策：`domain`（纯规则）/ `ports`（协议）/ `adapters`（实现）/ `usecases`（编排）/ `commands`（Click 薄壳）/ `presentation`（只读视图）六块，依赖单向 `commands → usecases → domain / ports ← adapters`。
- 理由：v7 单文件脚本靠约定与测试维系边界，改动一处易牵连抓取/提交/渲染；v8 要把「契约、恢复、可验证性」放在边界上，同时保持磁盘格式与页面字节级不变。
- 重审条件：层数成为机械负担或出现跨层环依赖时合并薄层；不得让 `presentation` 读库或联网。

## 15. 通用库「只适配、不重写」
- 决策：click（CLI）、urllib3（唯一 HTTP 出口）、tenacity（重试）、feedparser + defusedxml（订阅解析）、filelock（锁）、jsonschema（写入校验）、Pillow（可选图片）一律经薄适配器接入（`adapters/*`），不在业务层直接散落库调用；SSRF 安全策略、来源 Schema、字段映射与错误映射由 domain/ports/适配器自持。
- 理由：把安全边界（HTTPS-only、公网校验、钉扎、逐跳复验、大小/深度上限）握在自己手里，同时复用成熟库的协议实现与重试/退避细节。
- 重审条件：库的默认行为与安全策略冲突（如自动重定向、自动解压、外部实体）时必须继续用适配器覆盖；不得 fork 或 monkey-patch 库。

## 16. staging + 基线 + commit journal
- 决策：抓取产物先写 `database/staging/<run_id>/`（web/diff/batch/media/commit），TTL 30 分钟；`web-read` 记录配置 sha256 与 store baseline，`diff`/`update` 发现变化即 `E_RUN_STALE`；`update` 通过 journal 四阶段（prepared/applying/data_committed/committed）幂等提交，按 `applied` 断点续作。媒体文件名内容寻址（40 hex），快照 overwrite 只在指纹一致时允许覆盖，journal 的冲突保护识别 `overwrite` 标记。
- 理由：网络抓取与数据库写入解耦后，失败可保留证据、可重入、不重复追加；没有 SQLite 事务也能得到可验证的恢复语义；渲染只读已提交快照，不会把半成品带上页面。
- 重审条件：引入 SQLite 索引或真正事务存储时再简化 journal；TTL 若影响夜间长任务，可调大而非取消基线校验。

## 17. 渲染与媒体冻结
- 决策：`assets/template/`、`presentation/*` 的输出与 v7 逐字节一致（golden HTML/DATA 两哈希冻结）；媒体重编码（封面 480×270、头像 96×96、预算/退化和同名复用）保持 v7 语义，Pillow 缺失时只跳过重编码、功能不缺失；`render` 不联网、不依赖 SQLite、不读未提交 staging。
- 理由：页面是用户唯一感知的产品，重构不应改变它的任何字节；把 `page_data` 与 `inline_media` 独立后，媒体与数据可分别测试预算与降级。
- 重审条件：需要调整页面视觉或引入 WebP/AVIF 时先更新 golden，并记录在 CHANGELOG。

## 18. 发布链与缓存
- 决策：`tools/` 独立于 `scripts/`；manifest 覆盖 tests/tools/docs/锁文件；pack 与 verify 都执行白名单/路径规范化/压缩比/ZIP 结构校验；`check` 只查运行环境不修改发布物。
- 理由：发布物必须可复现、可审计、可被第三方校验；把安全拒绝放在打包前与校验时双保险，避免把 `config.json`、`database/`、缓存或恶意条目带出去。
- 重审条件：发布渠道要求签名分发时在 verify 之外增加签名步骤，不改变 ZIP 结构约定。


## 1. 缓存与 304 移除
不做条件请求/缓存兜底，直接写新快照：保留期内旧快照即缓存。重审条件：单日请求量成风控问题时再评估 304。

## 2. 宿主桥移除
不支持宿主代跑/inbox 回填：定位为「电脑生成、拷单文件给手机」。重审条件：重新主推手机端代跑时恢复。

## 3. 体积预算（单文件内联）
单文件交付后没有 images/ 可引用，页面每张图都必须以 data URI 出现，因此用预算而不是「外置图片」控体积：
- 抓取侧就取缩略图规格（B 站图床 `@480w_270h_1e_1c.jpg` / `@96w_96h_1e_1c.jpg`，失败回退原图），下载上限封面 1 MB、头像 256 KB。
- 构建侧 media.py 统一规划：封面重编码为 480×270、头像 96×96（JPEG q74、optimize、progressive），单张封面 ≤72 KB、头像 ≤18 KB，单期最多 60 张封面，整期图片原始字节 ≤900 KB（base64 后约 ×1.37），整页 ≤4 MB、页面数据 ≤2 MB。
- 超限的封面退化成文字卡并在状态条提示，头像超限回退首字；同一张图（内容寻址同名）只编码一次，页面与详情共用一个 data URI，详情载荷只传文件名。
- 缺 Pillow 时跳过重编码、只靠预算兜底（图片仍能显示，只是可能更早触顶）。
重审条件：真实照片级封面在 72 KB 下明显发糊，或单期封面数常态超过 60 张时，再评估 WebP/AVIF 与分页外置。

## 4. HTTP 永禁
只收 https；封面/头像经 models.https_url 升级；safe_http 删除明文 HTTP 分支、allow_http 与 _PinnedHTTPConnection，http URL 一律 PolicyError。重审条件：无。

## 5. NEW 语义边界
保留期内更早快照为窗口；id 或规范化 URL 命中即不新；热榜永不标 NEW（guid 漂移不误标）。重审条件：引入跨保留期指纹库时再扩大窗口。

## 6. schema 校验收缩
运行时不完整校验，doctor 抽样检查形状（旧 contracts.py 威胁模型随宿主桥移除失效）。重审条件：引入外部写入通道时恢复运行时校验。

## 7. 抓取不启用压缩（identity）
固定 Accept-Encoding: identity，不实现 gzip 解码：字节上限精确生效并规避解压炸弹。重审条件：带宽/超时恶化时增加 gzip/br、解压后上限与炸弹测试后再放开。

## 8. 热榜链接语义
热榜条目链接指向抖音搜索页（词条为关键词），非原视频链接（接口只返回词条与热度）。重审条件：接口提供内容链接/稳定视频标识后替换。

## 9. 新鲜度三态（未抓取 ≠ 未更新）
当日快照与昨日最新快照 id 集相同=unchanged（「没有更新」，stale=True）；今日未抓取=not_fetched（「数据截至 MM-DD · 今日未抓取」，stale=False）；其余=fresh（「最新更新 MM-DD」）。「未更新不显示封面」只作用于 unchanged；轮转窗口下不得把未抓取标成没有更新，状态条提示「部分关注今日未抓取」。重审条件：覆盖全部关注或改状态条语义时可重评，但不得混淆二者。

## 10. 交互列布局、嵌套卡片与 Apple Design 借鉴边界
- 列数：热榜桌面 3/4/5/6（默认 4）、手机 1/2（默认 2）；关注桌面 2/3/4/5/6（默认 2，4 个 UP 成 2×2，量纲「每行几位」）、手机 1/2（默认 2，量纲「每行几条」，人物块恒 1 列）；搜索「结果」桌面 2/3/4/5/6（默认 4）、手机 1/2（默认 2）；偏好存 localStorage 六键（热榜/关注/搜索 × 桌面/手机），分组独立，不写 config.json。控件标签与按钮效果同一量纲——旧版手机「关注=2」实际是 2 个半宽人物块、卡片被压到约 90px，标签与效果相反，beta.9 改成量纲随模式切换。
- 布局与详情：ui.js 只设 html 的 data-hot-cols / data-follow-cols / data-search-cols / data-layout-max，CSS 映射 --hot-cols / --follow-cols / --search-cols 与 --wrap-max；.sec-zone（扁平分组，无底色）→ .person（扁平分组，container-type:inline-size）→ .cards > .card（页面上唯一的盒子）。卡片同排等高（.cards align-items:stretch + .card display:flex），封面用 padding-top:56.25% 固定 16:9，标题两行 min-height、摘要三行、meta 用 margin-top:auto 贴底，所以同一 UP 的两张卡方框完全对称；同排只要有一张有封面，另一张补 .thumb.is-empty 等高占位（旧版无封面那张会被拉出大片空白）。详情 .detail-view（role=dialog、aria-modal）**复用页面上同一个 .person/.cards 盒子**（宽度按 --person-cols 反算，与页面卡片同宽、同 2×1 排版），最多 20 条并标注；顶栏「← 返回」；浮层锁 body 滚动并按 clientWidth 差值补 padding（滚动条消失不重排），关闭时瞬时回滚到原 scrollTop → 开关详情零重排，返回后原页面 rect 完全一致；打开时用触发框 rect 设 --from-top/right/bottom/left 做 clip-path 展开；Escape/返回关闭、aria-hidden/inert、Tab 焦点环、关闭恢复焦点与滚动；不接 history/popstate；详情卡无 data-search；同一关注跨分区只一个详情节点（detail-N 按身份唯一，z 字段合并该 UP 的全部分区）。
- 头像：B 站视频响应/公开 acc/info 或 RSS channel image/Atom icon、logo，经 https_url/safe_url/safe_http/魔数校验，按 sha1 存 database/covers/，快照可选 avatar_file，GC 计入引用；失败/缺失/超预算回退首字，同内容覆盖无新头像保留旧值；acc/info 非官方无 WBI。
- Apple Design 借鉴边界：借鉴 Response（原生 click 同帧）、Interruptibility（可逆切换/Esc）、Wayfinding（控件近内容、详情头复用信息、返回恢复焦点滚动）、Materials & depth（仅工具栏/详情头半透明，正文实色）、Typography（系统字体、tabular-nums、相对字号）、无障碍降级（reduced-motion/transparency/contrast、focus-visible/ARIA/Tab）；不照搬 Motion/React、手势/spring/动量/声音触觉、Apple 字体资产或固定布局。重审条件：需手势/动画库或超 20 条浏览时再评估；官方头像接口出现再替换 acc/info。

## 11. beta.7 瘦身、提速与结构取舍
- 详情数据驱动：index.html 不再静态输出 .detail-view/.detail-card；紧凑 details（detail-N，≤20 条），app.js 首次点击用 createElement/textContent 构建并缓存复用，初始 HTML 只含首屏正文；20×20 夹具 HTML 203 KB→约 34 KB，总 payload 约 111 KB（约 55%）。重审条件：需无 JS 读全部历史时再评估预渲染/分页。
- 守卫与去重：页面数据 PAGE_DATA_MAX_BYTES 守卫、json_for_script 转义，前端禁 innerHTML/eval/定时器/网络；safe_http 删 HTTP/allow_http；图片统一 https_url 与 _download_image/_download_batch；CLI 拆 cli.py/commands.py/cli_text.py，render 拆 media.py；config 规则表与 people_by_identity/resolve_person_any；compose 提供 iter_ordered_blocks/view_items(include_detail=True)；search 倒序去重只对获胜 id 构造 Item/payload 并重放旧顺序后稳定排序。重审条件：模块膨胀时在边界内去重；增量索引时再评估排序键。
- 仓库清理：删除 .github/、.gitignore（保留 .gitattributes 作为固定资产，fixed-assets 夹具锁定）；pack 拒绝扫描与 verify_release 看守；恢复 Git/CI 另行添加且不入 manifest。

## 12. beta.8 单文件化与交互修正
- 交付形态：每期只产出一个 `result/<日期>-第N期.html`，搜索页一个 `result/全库搜索.html`；不再有文件夹、images/、data.js 与「跳最新一期」页面。数据改为内联 `<script id="dailybrief-data" type="application/json">`，CSP 相应允许 `img-src data:` 与 style/script `'unsafe-inline'`（单文件内联所必需，仍是 `default-src 'none'`、无任何外部来源）。重审条件：需要多设备同步或增量更新时再评估外置资源。
- 体积与图片：见第 3 条；图片解码失败由 ui.js/app.js 的 error 事件降级为文字卡，所以手机 file:// 直接打开不会留破图。重审条件：出现大量超大封面时评估服务端 WebP。
- 编码：输出带 UTF-8 BOM 且 `<meta charset="utf-8">` 在前 1024 字节内，避免部分手机浏览器按本地编码解析导致乱码。重审条件：无。
- 交互修正：详情复用页面盒子 + 不锁滚动（布局零跳变）；跨分区同一 UP 的头像/详情指向同一 detail-N；build 不再自动刷新搜索页（只交付日报本身）；按钮绑定统一走事件委托（data-detail-target / data-detail-close / data-layout-group），避免反向与错绑。重审条件：用户更想要详情全宽多列时，只需改 .detail-person 的 max-width。
- 抓取提速：头像与封面合并为一次线程池（并发 8、预算 60 秒），URL→文件名缓存（database/covers/_urls.json）让同一 URL 二次运行不再发请求，B 站优先取缩略图后缀。重审条件：图床限流或带宽成为瓶颈时再降并发。

## 13. beta.9 排版、对称与闸门
- 扁平分组：分区与人物块不再套盒子（去掉「分区面板→人物面板→卡片」三层嵌套），卡片是页面上唯一的盒子；人物块不再被拉成等高，避免右侧出现空盒。重审条件：需要把人物块做成可折叠面板时再评估。
- 对称靠占位而不是靠运气：同排只要有一张有封面，另一张补 16:9 的 .thumb.is-empty（「无封面」），两张卡方框完全一致；图片加载失败同样保留占位。重审条件：用户更想要「无封面就整排改成文字卡」时改 render 的 any_cover 判定即可。
- 详情零重排靠三件事：复用页面同一个 .person/.cards 盒子、锁 body 滚动并按 clientWidth 差值补 padding、关闭时瞬时回滚 scrollTop（临时 scrollBehavior:auto）。重审条件：需要详情内再开二级浮层时再评估滚动栈。
- 控件量纲随模式切换：桌面「关注」是每行几位人物，手机是每行几条卡片（人物块恒 1 列），标签与按钮效果永远同一量纲。重审条件：平板横屏要独立档位时再拆第三种模式。
- 菜单闸门每次开场重新武装，30 分钟过期放行：既保证「什么都没说就启动」一定弹菜单，又不会让未回答的菜单永久拦住定时任务。重审条件：定时任务改为显式 --force 时可缩短或取消过期时间。

## 保留期口径与发布包构成
保留 N 天=含今天最近 N 个自然日；fetch 结束自动清理，result/ 仅 cleanup --result-days 清理（删超期单文件）。发布 zip = manifest 列出的 38 个生产文件 + manifest.json + tests/、tools/、docs/ 普通文件（仅 manifest 计入哈希）；tests/tools/docs 由 verify_release 前缀白名单与禁止扫描看守。
