# 使用手册

入口固定为 python scripts/cli.py（Windows 用 python，macOS/Linux 可用 python3）；无 workspace/out 参数，路径相对 skill 目录。--json 可放任意位置；退出码 0 成功（含门禁停住）、2 参数/配置/数据错误（未知异常也结构化退出 2；DAILYBRIEF_DEBUG=1 时 stderr 打印 traceback）。

| 命令 | 作用 | 关键参数 |
|---|---|---|
| entry | 门禁：输出菜单/记录状态 | --mark-only、--choose N |
| fetch | 只抓取写 database/ | --dry-run、--subject X（可重复） |
| build / run | 只生成 / 先抓后建 | --date YYYY-MM-DD |
| list | 数据库清单 | --days N、--month YYYY-MM |
| search | 重建全库搜索页 | --refresh、--force |
| cleanup | 清理超期数据（默认预演） | --apply、--result-days N |
| edit / show / doctor | 改关注、分区、设置 / 查看 / 自检 | 见下 |

--subject 接受身份键（bilibili:123456 / rss:host-xxxx）、裸 UID、空间链接、RSS 地址或显示名；只抓指定关注，不抓热榜、不参与轮转、不改写 people_cursor。fetch/build/run/search --refresh 受菜单门禁约束；身份解析一次建索引（people_by_identity / resolve_person_any）。

## 关注、分区与设置

B 站按 UID，RSS 按规范化订阅地址（仅 https）；显示名不改身份与目录；同名不同 UID 是两个人；删关注自动移出所有分区。成员可写身份键、裸 UID、链接或显示名（重名要求改用 UID）。设置：热榜条数 1–30（10）、每人条数 1–5（2）、保留天数 1–3650（30）、封面 true、未更新不显示封面 false（仅当日重复且 id 集与昨日相同不嵌封面）、定时.时间 HH:MM（08:00）；布尔值支持 true/false、1/0、开/关、是/否；规则表单一维护（SETTING_RULES）。

## 目录与保留

    database/{热榜,up主/<UID>,rss/<feed-key>}/<日期>/<NNN>.json、covers/<sha1>.<ext>、_state.json

同日多次抓取：内容相同覆盖当天最后一份（只读一次旧文件保留旧头像、只更新抓取时间），不同内容写下一号；日期用本地时区 YYYY-MM-DD。超期日期目录在 fetch 结束删除并回收无引用封面；result/ 默认永久保留，仅 cleanup --result-days N 删旧 `<日期>-第N期.html`（单文件，不动 `全库搜索.html`）；cleanup --apply 成功后同锁刷新搜索页。备份 config.json 与 database/ 即可。

## 构建、搜索与页面

- 每期一个文件 `result/<日期>-第N期.html`（N 为当日第几期，不补零）；搜索页一个文件 `result/全库搜索.html`。CSS/JS/数据/图片全部内联，文件带 UTF-8 BOM；CSP 为 `default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'`（单文件内联所必需，无任何外部来源）。
- 日期页「热榜」（桌面 3/4/5/6 默认 4；手机 1/2 默认 2）与「关注」（桌面 2/3/4/5/6 默认 2，量纲「每行几位」；手机 1/2 默认 2，量纲「每行几条」，人物块在手机上恒 1 列）；搜索页「结果」（桌面 2/3/4/5/6 默认 4；手机 1/2 默认 2）。控件由 ui.js 按唯一档位配置生成，标签与按钮效果同一量纲；偏好存 localStorage 六键 dailybrief-cols-{hot,follow,search}-{desktop,mobile}，不写 config.json。
- 分区与人物块是扁平分组（不套盒子，卡片是唯一的盒子），人物块按关注列数换行不折叠；顶部真实头像或首字圆形头像、名字/来源/新鲜度与「全部 N 条」，下方 2 期小卡默认并排 2 列（手机由控件决定每行 1 条或 2 条）；封面 16:9、标题固定两行高度、摘要三行、元信息沉底，同排卡片等高；同排只要有一张有封面，另一张补等高「无封面」占位。
- 点击头像/首字打开全屏详情：粘性栏含「← 返回」、头像、名字、来源、分区标签与条数；正文复用页面上同一个 .person/.cards 盒子（与页面卡片同宽、同 2×1 排版），展示最新快照条目（单关注最多最新 20 条，超出标注「共 N 条 · 显示最新 20 条」）；浮层锁定页面滚动并按滚动条宽度补 padding（body.detail-open + overscroll-behavior:contain），开关详情零重排、返回后位置与布局完全一致；Escape/返回关闭并恢复焦点与滚动，Tab 焦点留在对话框内；详情卡无 data-search、不计入搜索；不接 history/popstate。
- 详情来自内联 JSON（`<script id="dailybrief-data" type="application/json">`）的 details 紧凑载荷（detail-N 按身份唯一；关注 n/s/t/a/z/i，条目 i/t/s/u/r/a/p/n/c，映射见 maintain.md），首次打开由 app.js 用 DOM API 构建并缓存复用；初始 HTML 只有首屏静态正文与头像按钮，无静态详情 DOM；页面数据 >2 MB 或整页 >4 MB 构建报错。
- 真实头像尽力获取（B 站视频响应/公开 acc/info；RSS channel image 或 Atom icon/logo），经 https_url、safe_http 与魔数校验后按 sha1 存 database/covers/，快照可选 avatar_file；失败/缺失/超预算回退首字且不报主错误；覆盖时无新头像保留旧值；GC 计入引用。页面只内联本期用到的图片：封面缩到 480×270、头像 96×96（JPEG q74，缺 Pillow 时跳过重编码只做预算），同一张图在 HTML 里只出现一次，详情卡复用页面上同名 img 的 data URI。
- 模板错误/缺失直接报错；build 默认今天为页面日期，「数据截至」取实际使用快照的最新抓取日期。每人取抓取日期 ≤ 页面日期的最新快照；三态：重复且 id 集未变为「没有更新」，今日未抓取为「数据截至 MM-DD · 今日未抓取」，其余「最新更新 MM-DD」；未抓取块不隐藏封面。热榜用抓取时刻作 seen-at；B 站/RSS 缺发布时间保留空串、不伪造时间并置底；热榜取当天最新快照，缺失回退最近一期并标注。已移除关注的快照保留期内仍在但不进搜索索引。
- 全库搜索只在用户明确要求时生成（菜单 5 / search --refresh / cleanup --apply），build 只交付日报本身；倒序去重（新快照覆盖旧、同快照后项覆盖前项），按发布时间新到旧，上限 5000 并标注截断。日期页搜索只筛当前页并高亮；计数按去重条目（卡片带 data-id）。搜索页与日报一样是单文件，任一字节变化即重写（JSON 输出 changed）；搜索卡与详情卡共用 ui.js 卡片构建器：封面来自内联 assets 映射，失败移除封面退回文字卡，外链仅 http(s)，跳转仅同目录 `<期>.html`。

## 上限与排障

- 下载侧：封面单张 1 MB、头像单张 256 KB；内联侧：封面单张 ≤72 KB、头像 ≤18 KB、单期最多 60 张封面、整期图片 ≤900 KB、整页 ≤4 MB、页面数据 ≤2 MB，超限封面退化文字卡并在状态条提示（media.py 统一规划）。单关注详情最多 20 条；索引 5000 条。
- 单次抓取最多 30 关注，线程池 8、总预算 90 秒；头像与封面合并为一次线程池下载（并发 8、预算 60 秒），同一 URL 命中 database/covers/_urls.json 缓存就不再发请求，B 站图床优先取 480w/96w 缩略图后缀。超过按名单轮转（people_cursor 存 _state.json，移除后取模，写状态前中断不前移），文本输出显示区间与下次起点。
- 排障：只输出菜单→先 entry --mark-only 后 --choose N（--mark-only 每次开场都会重新武装门禁，30 分钟内未选择才拦截，超时自动放行）；「另一个任务正在运行」→等锁释放；config 报错→按字段修改或 edit；RSS 失败→确认 https 地址；无封面→查封面设置/下载失败/内联预算；样式异常→doctor check 与 assets/template/style.css；manifest 不符→重建 manifest；snapshots 失败→删损坏快照后重新 fetch。skill 目录需可写；其余限制见 CHANGELOG.md「已知限制」。
