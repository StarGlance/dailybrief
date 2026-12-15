# 安全说明

## 网络出口（HTTPS-only）
所有请求经 scripts/safe_http.py：仅 HTTPS，已删除明文 HTTP 分支、allow_http 与明文连接类，http URL 一律拒绝；仅 80/443 端口；URL 不带用户名/密码；拒绝私网、回环、链路本地、组播、保留地址与云元数据地址。解析后对全部地址公网校验并钉扎 IP，保留 TLS SNI 与证书校验；重定向最多 3 次且每跳重新校验解析；响应上限 8 MB。封面/头像 URL 统一经 models.https_url 升级与 safe_url 校验；抓取失败只影响单个对象，不写快照、不进页面。

## 不碰与本地数据
不登录、不用 Cookie、不带账号凭据；不抓付费内容、不绕访问控制；不下载可执行文件。封面/头像只接受 jpeg/png/webp 并校验魔数（以字节魔数为准，不采信服务端 Content-Type；内联侧同样先验魔数）；下载侧封面单张 1 MB、头像单张 256 KB，都走 safe_http、HTTPS 与字节上限；内联侧封面重编码为 480×270（≤72 KB）、头像 96×96（≤18 KB），单期最多 60 张封面、整期图片 ≤900 KB。

database/ 存规范化 JSON 与 sha1 命名的封面/头像（均在 covers/），保留 30 天并回收无引用文件。头像来自 B 站公开资料/视频列表或 RSS feed 图标；快照可选 avatar_file 仅存 covers/<basename>，失败只记计数、不阻塞写入，页面回退首字。标题/摘要等写入前剔除双向控制与零宽字符（U+200B–U+200F、U+202A–U+202E、U+2066–U+2069、U+FEFF），防视觉欺骗。

## 页面与发布
- 详情数据在内联 `<script id="dailybrief-data" type="application/json">`（原 data.js 形态），经 json_for_script 转义 <、>、&、U+2028/2029；app.js 首次打开详情只用 createElement/createTextNode/textContent 构建并复用 DOM，不用 innerHTML；外链仅 http(s)，图片仅 data URI（由 media.py 按预算重编码后内联，不引用任何本地路径），不受信文本单遍替换进模板、不会被再次当作占位符或脚本模板解析，跳转仅同目录 `<期>.html`。
- 页面 CSP 为 `default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'`：单文件内联所必需，但不加载任何外部脚本/样式/图片/字体；result/ 只有单文件 HTML；发布临时文件用 tempfile.mkstemp 原子替换并失败清理；布局偏好只存 localStorage，详情状态只存临时 DOM。
- pack 对 config.json、database/、result/、__pycache__、临时目录、日志、系统垃圾文件与符号链接/重解析点保持拒绝扫描（仓库根 .git 仅忽略、绝不入包；嵌套 .git 与 zip 内 .git 仍禁止）。

## RSS 解析
解析前对响应全文（非前 8KB）拒绝含 DOCTYPE 或 ENTITY 的文档，避免实体扩展攻击；无 DTD 时实体引用按未定义实体解析失败。解析后限制 XML 深度 ≤64，单源最多 100 条，响应上限 2 MB。

## 报告问题
附复现步骤与命令输出（隐去个人订阅地址），不要在公开渠道贴完整配置。
