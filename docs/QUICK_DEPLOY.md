# 生产快速部署

v3.9.197 只调整手机端关联文章轮播在没有独立手机封面时的背景。普通主站发布，保留采集版本 3.9.195、原六项调度和持久化媒体目录。构建 API、Web 和 importer，无迁移或采集逻辑变化。按文章手册在 Web 启动前部署手机封面，确认公网图片可访问后再核对目标文章与配置。若文章已换或已有手机图，保留当前设置。回滚到 v196 时保留文章与配置，独立手机图也可在 v196 显示。

v3.9.196 处理 v195 整批发布时出现的目录查询超时。单商品批量翻页复用已有排序，历史统计重试保留退避，详情页区分查询繁忙与商品不存在。主站使用原 Compose 组合，构建 API、Web 和 importer。保留两端的 `COLLECTOR_RELEASE=3.9.195`、采集服务单元、原六项调度、文章封面及轮播设置。没有采集、发布流水线或数据库架构变更。发布前确认 v195 的完整多来源和库存任务已发布，核对异常来源与人工隐藏状态。验收包括有货及缺货混合翻页、商品详情、店铺库存、站点地图、历史快照、文章缓存与运行日志。回滚使用本次主站备份和 v195 镜像，保留新增观测。

v3.9.195 合并 v194 补丁和已隐藏报价的并发审核保护。线上从 v193 直接升级，主站与广州使用同一标签。保持单一发布服务、原六项调度和持久化文章素材，按下文完成多来源发布、库存及人工隐藏状态验收。无数据库迁移。回滚使用本轮备份与两端的 v193 镜像，保留新增观测。

v3.9.194 修正 v193 库存同步验收发现的积压和时间显示。主站重建 API、Web、importer。广州与主站在当前批次完成后同步更新 COLLECTOR_RELEASE，按 COLLECTOR_DEPLOY.md 验收工作容器、每批入库延迟和最近一次全量快照时间。保留原有调度、站点配置与持久化文章素材。无迁移。回滚使用本轮备份和两端的 v193 镜像。

v3.9.193 更新链动库存分批回传、按店核验、发布队列及移动端文章轮播。无数据库迁移。按下文及 COLLECTOR_DEPLOY.md 在主站与广州分别准备回滚点，保留生产 Compose 组合和原六项调度。先等旧任务完成并核实无残留导入器，再切换两个节点的 COLLECTOR_RELEASE。主站重建 API、Web、importer、crawler，安装本版发布服务单元并重载 systemd，广州构建匹配的采集和检测镜像。按既有流程重建文章缓存。

验收包括实际多来源发布、链动首次分批入库与前台读回，核对待确认报价不计入有货或最低价。对照发布前来源清单逐项检查抓取异常，不得把抓取失败当作空店。回滚时先暂停调度并确认当前批次结束，恢复两端原版本设置、服务单元、应用源码及镜像，保留 PostgreSQL 与采集数据。

v3.9.192 在广告与中转站 → 首页轮播中新增播放与动效配置和试播。沿用 `system_settings`，无迁移。保留线上总开关、自动播放状态、排序、排期和现有内容。未配置时按原间隔 7 秒、淡入淡出 220 毫秒、停留 5 秒后用 2.6 秒缩至标准高度。普通主站发布，保留四份 Compose、原六项调度和 `COLLECTOR_RELEASE=3.9.175`，按手册重建 API、Web、importer 和文章缓存。构建使用真实 AI 服务公开快照，无需完整多来源刷新。

切换前备份广告、轮播及 SglblAPI 站点原始公开链接。切换后先确认两个新版 WebP 返回 200，再预览并通过后台仅更新 23、28、29、30 的标题、说明和按钮，站点 34 的公开链接逐字复用广告 23 的带码注册地址，轮播 25 更新标题、按钮、替代文本及桌面和手机海报。保留原 Logo、新窗口、统计和其他投放。不可重跑初始化轮播脚本。核对公开页面、AI 服务快照、后台试播和原有开关。应用回滚前用备份恢复这些字段，保留新增动效设置，旧版忽略该设置。

v3.9.191 接续尚未切换的 v190。生产候选证明热门探测的 LIMIT 会误选 observed_at 索引并扫描大量其他快照/平台行；本版先物化符合原条件的 ID/时间集合，再排序选 1500 条，生产只读验证约 0.28 秒，原检测语义不变。保留 v190 店铺统计快照、独立刷新与原全部门禁，无数据库迁移，不要求完整多来源刷新。先检查 v190 状态无 switched_at、线上 API/Web 仍 v189、原六个 timer 仍暂停，验证 `20261229_175333` 的数据库/源码备份及四个 rollback 镜像后沿用同一回滚点，不重复备份。使用新 v191 干净提交、精确 CI、Tag/Release与独立 staging 目录，重建 API/Web/importer，重新执行 v190 的生产快照内容/零历史SQL/热点读取验收后切换。广告、轮播、采集 pin、文章缓存重建及原 timer 恢复要求不变。

v3.9.190 补齐恢复采集后暴露的店铺历史统计冷读。店铺信号（近 30 天价格变动、生命周期、上下架、低价比例等）使用 API 私有 `shop-signals.json`，与历史统计同一后台 worker 在新发布、已提交修改和每小时兜底时更新；全市场中位数只计算一次。访客读取仅检查店铺公开性并读快照，缺失时返回既有可空字段，不回退历史聚合、不伪造零值。热门 16688 调度先限定最多 1500 个候选 ID，再读取必要字段；2 小时与 24 小时点击热度合并一次查询，保留检测频率、优先级、冷却与队列上限。

v190 为普通 API/Web 修复，无新增数据库迁移，无 crawler/pipeline/shared_http 变更，不要求完整多来源刷新；不要再运行旧版迁移。按正常流程保存当前 v189 回滚点，暂停原六个 active timer，等待当前发布锁自然释放，用户已允许超过 15 分钟且禁止强杀。保留四份 Compose、`COLLECTOR_RELEASE=3.9.175`、原快照目录权限和挂载，重建 API/Web/importer。切换前用新镜像只读生产库预生成店铺快照，验证原店铺统计等价、店铺/报价详情不查询 offer_history，以及热门筛选的只读耗时；缺少完整文件或校验失败不得切换。按文章手册重建缓存，核对广告26/轮播4及原话术、实际页面和恢复调度后的日志。完成后仅恢复原 active timer。回滚 v189 忽略新派生文件，不恢复数据库。

v3.9.189 将价格历史与搜索热度统计移至 API 后台快照。历史按产品、来源、UTC 日一次批量聚合，保留 90 天、可见性、交付方式异常低价及加权中位数口径；新报价版本、后台已提交修改触发更新，每小时兜底。搜索点击热度每十分钟生成私有派生文件，不含原始 IP。历史访客接口只读快照，不进入数据库并发队列；缺文件返回 202，前台有限重试，不回退海量实时聚合。刷新失败保留上一份完整文件。

v189 接续未切换的 v188，先验证 API/Web 仍为 v186、原备份和四个 rollback 镜像完整、原六个 active timer 仍暂停，沿用 `20261229_155654` 回滚点；不得重建备份或移动旧 Tag。完成精确提交 CI 与 v189 Tag/Release，在新的独立 staging 目录检查构建包与四份 Compose。沿用 v37 幂等迁移（生产已完成），不新增索引或修改业务数据；本次接续发布仍要求完整多来源发布门禁。

v189 切换前从新 API 镜像查询 UID/GID，创建独立 `data/catalog-snapshots` 目录并授予该用户 0700 权限，仅 API 挂载到 `/app/catalog-snapshots`，禁止 Web/Caddy 或 public-data 暴露搜索词。用新镜像和生产数据库只读会话预生成 history.json 与 search-popularity.json，文件 0600。验证完整产品/来源内容、与原历史统计一致、并发历史请求零 SQL、搜索和大店读取不超 Web 六秒预算；该门禁替代旧版实时历史 SQL 的时限检查。生成失败或内容校验失败不得切换。API/Web/importer 均重建，保留 `COLLECTOR_RELEASE=3.9.175`、四张轮播、26 个广告及原话术和链接，按文章手册重建缓存。核对线上版本、快照生成时间、真实页面及短窗错误日志后，仅恢复原六个 active timer。应用回滚保留派生快照和 v37 索引，不回滚数据库。

v3.9.188 接续尚未切换容器的 v3.9.187 发布。v37 新历史索引已在生产成功建立，旧历史索引保留；SQLAlchemy 2.1 将 INCLUDE 元数据放在 dialect_options.postgresql_include，旧校验字段导致流程在删除旧索引前安全中止。本版使用该正式方言字段，并让 PostgreSQL 迁移与历史打包测试使用 CI 的 SITE_TEST_DATABASE_URL。不得跳过迁移校验；用本版镜像重跑 v37 后才继续 staging。沿用 v187 的查询修复、完整发布门禁与保留项。

接续同一次未切换的发布时，先检查 v187 状态记录不存在 switched_at，API/Web 仍运行 v3.9.186；验证原数据库/源码备份及四个 rollback 镜像，沿用原 active timer 清单和回滚点，不重复执行备份或擅自恢复调度。在新的独立 staging 目录校验 v188 的干净提交、CI、Tag 和构建包，再安装源码、重建 API/Web/importer、重跑幂等 v37、完成候选验证及完整多来源发布。任一门禁失败保持不切换；最终仅恢复原先 active 的 timer。

v3.9.187 修复报价搜索、价格历史和大店页面的查询超时。历史价格合并为一次索引范围聚合，按日打包直方图并隔离冷请求并发；搜索跳过无须执行的否定词替换和长描述匹配；热门探测候选只读取目标字段。保留历史统计、搜索相关性、报价排序、广告和检测频率。包含 v37 索引迁移 `scripts/migrate_catalog_reads_v37.py`：在线建立 `(offer_id,currency,observed_at,id) INCLUDE(price,stock_status)` 历史索引和商品生命周期覆盖索引，验证后仅替换被完整覆盖的旧历史索引，不修改业务记录。先在独立 PostgreSQL 16 连续演练两次，切换 API 前用本版 API 镜像执行；失败时不得切换容器。应用回滚保留这两个索引，不恢复数据库。

v3.9.187 保留四份 Compose、原调度和 `COLLECTOR_RELEASE=3.9.175`；重建 API、Web、importer，按文章手册重建缓存。生产构建继续使用真实 AI 服务公开快照，禁止混入测试库资料。暂停原 active 的 collector 与备份 timer，允许等待发布锁超过 15 分钟，不强杀任务。本版涉及数据库索引，必须完成一次完整多来源发布门禁。验收报价目录、ChatGPT Plus 历史、大店及其分页；记录冷/热查询耗时与切换后错误日志，并核对 AI 服务 ISR、四张轮播和赞助配置保持正常。

v3.9.186 将主站 AI 服务页改为后台公开快照与整页 ISR。检测完成、模型同步及后台站点/广告/开关提交后触发发布，60 秒重算兜底；原子替换失败保留旧文件。Web 只读共享文件，版本变化时认证失效并预热 `/relays`，访客只检查小版本号，切换视图不再重新请求页面。保留模型详情、历史、画作与点击统计的既有接口。无数据库迁移，不改变探测频率、广告配置或采集 pin；保留四份 Compose、原调度与 `COLLECTOR_RELEASE=3.9.175`，重建 API、Web、importer 并按文章手册重建缓存。本版不要求完整多来源刷新，用户已允许等待发布锁超过 15 分钟，禁止强杀发布任务。

v3.9.186 新增独立的 `data/relay-snapshots` 共享目录：切换前从新 API 镜像读取 app 的 UID/GID，创建宿主机目录并授予该用户写权限，Web 只读挂载；不得放宽原有报价快照挂载权限。确认既有 `CONTENT_REVALIDATE_KEY` 在 API/Web 一致且至少 32 字符、`CONTENT_WEB_URL` 指向内部 Web。发布构建前仅用生产公开资料生成初始 `directory.json`，通过 `RELAY_SNAPSHOT_DIR` 指向它进行预渲染，禁止将模拟预览库带入发布。先切换 API 并核对新文件的公开站点数、广告、开关与权限，再切换 Web；后台预热成功、HTML 的 `relay-snapshot-revision` 与文件一致且重复请求为缓存 HIT 后才交付。验收真实内容加载、列表/卡片本地切换与按需模型详情。应用回滚保留此派生目录，旧应用忽略它，不恢复数据库。

v3.9.185 将 AI 服务列表的检测与画作摘要改为批量查询，模型正文仅在展开详情时获取；新增公开 `/api/v1/relays/{id}/models`，每次检查主站开关和站点公开状态。PC 与手机导航统一未选中颜色，「全部」报价页三张赞助卡同排。无数据库迁移、采集或检测任务变更，保留四份 Compose、原调度及 `COLLECTOR_RELEASE=3.9.175`，重建 API、Web、importer，并按文章手册重建缓存；本版不要求完整多来源刷新。用户明确允许等待当前发布锁超过 15 分钟，不得强杀发布任务。

v3.9.185 Web 健康后先备份后台全部 `ads`，将 `scripts/configure_sglbl_catalog_ads.py` 复制进 API 容器。先预览并保存输出，再带 `--apply`：只复制现有广告 23 到 `catalog_top`、`claude_feed`、`claude_detail`；「全部」页保持 LLMPort、DStar、SglblAPI 三卡顺序，不修改任何旧广告话术、链接、排期或开关。核对两端入口、推广参数、点击归因、实际选中导航及按需模型加载；对比同网络下 AI 服务接口/页面响应与体积。回滚应用前停用本次新建的三条广告，不修改原有广告、不回滚数据库。

v3.9.184 将主站桌面侧栏、首页顶部与手机底栏收拢为报价目录 / AI 服务 / 更多，保留全部次级入口，桌面点击 Logo 回首页。新增第四张纯图片 AI 服务轮播；DStar 赞助卡采用新版官网的深空视觉与单独设计的双色平面 Logo。自动更新弹窗接入后台内容、按钮和开关配置，旧消息默认关闭，内容版本更新后重新提示。配置复用 `system_settings`，无数据库迁移、采集或检测变更。保留四份 Compose、原有调度与 `COLLECTOR_RELEASE=3.9.175`，重建 API、Web、importer，按文章手册重建历史文章缓存；本版不要求完整多来源刷新。

v3.9.184 切换后，先备份后台 `home-banners`、DStar 的 `ads` 配置和 `feature-notice`。将 `scripts/configure_ai_services_banner.py`、`config/homepage-ai-services-banner.json`、`scripts/configure_dstar_sponsors.py`、`config/dstar-sponsor-refresh.json` 复制进 API 容器。两脚本均先预览后带 `--apply`：前者只追加第四张站内推荐，不改旧轮播、排序和总开关；后者仅更新 DStar 各赞助位的 Logo，保留每个广告位原有的标题、说明、按钮文案、推广链接、位次、排期和开关，拒绝夹带话术变更。图像随 Web 发布。确认原三张仍按视频 / SglblAPI / 资讯排列，第四张 `/relays` 跳转有效，DStar 原话术和推广参数保留，后台「自动弹窗消息」可编辑且旧消息关闭。回滚前停用第四张并从配置备份恢复 DStar 图标；保留新的消息配置记录，不回滚数据库。

v3.9.183 保留管理员核对过的 16688 官方域名：同一数字店铺身份或现有别名链接不会被后续采集改回另一官方域名，公开商品地址随店铺官方域名输出。采集记录与身份验证仍按原规范化规则，价格库存继续更新；不同数字店铺、外站及带查询串的覆盖仍拒绝保留。无数据库迁移，保留四份 Compose、采集 pin 与原调度，重建 API、Web、importer 并重建文章缓存。涉及 pipeline，按本手册完成一次完整多来源发布。针对收录单 #1035 的后台修正须先保存相关记录，只改对应两家店的展示名、16688 地址与两条已抓到的验证服务分类；不恢复已人工屏蔽的引流商品，不改报价与观测时间。验证后续发布保留人工分类、店名和官方链接。

v3.9.182 修复第二张赞助 Banner 首次切换只显示底色的问题：最多三张海报提前加载，仅第一张高优先级；纯图片加载中或失败时保留标题与链接，成功后移除覆盖文字。图片缓存命中也同步就绪状态。无新增迁移或配置修改，保留 v3.9.181 三条轮播、原站 Logo、推广链接和开关状态，按常规重建 API、Web、importer 与文章缓存。若接续尚未完成验收的 v3.9.181 发布，继续其原调度暂停记录和完整多来源发布门禁，最终只恢复原先 active 的 timer。验收包含禁用缓存、受限带宽下的首次切换，以及海报失败时可读可点击的回退画面。

v3.9.181 新增可配置的首页轮播，支持视频、纯图片和图文、原始 Logo、独立总开关、五种跳转、文章关联、排期、排序和点击统计。桌面首次展示停留 5 秒，随后用 2.6 秒收拢；后台关闭后整个区域消失。包含 v36 迁移 `scripts/migrate_home_banners_v36.py`：仅为 `ad_slots` 增加十一个轮播字段，旧广告不改位置、链接或点击数。先在临时 PostgreSQL 16 连续执行两次验证幂等，再在切换 API 前使用新 API 镜像执行生产迁移。保留 collector-control、collector-local、现有调度、隧道和 `COLLECTOR_RELEASE=3.9.175`；重建 `api`、`web`、`importer`，按文章手册重建缓存。因涉及数据库结构，完成一次完整多来源发布门禁。

v3.9.181 Web 健康后，将 `scripts/configure_home_banner_launch.py` 与 `config/homepage-banner-launch.json` 复制进 API 容器，先运行不带 `--apply` 的预览并保存输出，再带 `--apply` 配置。顺序为文章 163 的原视频、SglblAPI 纯图片赞助、Grok 4.8 文章 192；脚本按 slug 解析真实文章 ID，赞助链接逐字复用生产广告 23 的地址及推广参数，并设置新窗口。海报 `/banners/sglbl-ai-workflow.webp` 随 Web 发布。脚本不重复创建已配置项；未知旧轮播会中止，写入期间总开关保持关闭，全部校验后才开启。上线验收三条顺序、视频范围请求 206、海报 200、新窗口推广链接和第三条文章地址。应用回滚前关闭 `home_banner_enabled`，不删除新列或既有投放数据。

v3.9.181 调度沿用 [COLLECTOR_DEPLOY.md](COLLECTOR_DEPLOY.md) 的独立通道配置：旧 inventory/refresh/discover 三个 timer 已禁用，不得因下方历史命令重新启用。发布前记录当前 collector-inventory、collector-scan、collector-discover、collector-publish、collector-hot-ldxp timer 的 active 状态，暂停这些任务入口，按下方规则等待现有刷新锁，不强杀正在发布的 importer；完成验收后仅恢复原先 active 的 timer。保留采集与隧道服务、版本 pin，不启动第二套 LDXP 调度。

v3.9.180 修复库存发布后首次访问店铺详情仍读到旧报价的问题。详情页使用 API 按快照版本管理的缓存，保留单次请求内的复用。普通主站发布，保留 collector-control、collector-local、原有调度、隧道和 `COLLECTOR_RELEASE=3.9.175`。重建 `api`、`web`、`importer` 和文章缓存，无数据库迁移。验收店铺页首次访问时的库存、价格、商品数量和观测时间与最新公开接口一致。

v3.9.179 修复库存采集成功后因并发变更丢失整批更新的问题。仅继承快照的报价保留线上修改，真实写冲突最多重试两次，定向快刷期间错过的库存批次合并补跑。HTTP 扫描保留最新的 LDXP 全量和快刷结果，复检按店铺实际观测时间结算。复用批次分类索引，先读取旧快照的价格再导出新快照。无数据库迁移，沿用广州和主站 `COLLECTOR_RELEASE=3.9.175`、两份采集叠加配置及原有调度，重建主站 `api`、`web`、`importer` 和文章缓存。使用新版发布器完成真实库存与多来源发布，核对采集时间、公开报价、快照、目录和提醒版本。

v3.9.178 让已赞助的 SglblAPI 中转站在列表和卡片视图复用顶部的 `/sponsors/sglbl.svg`。普通主站发布，保留 collector-control、collector-local、原有调度、隧道与 `COLLECTOR_RELEASE=3.9.175`，重建 `api`、`web`、`importer` 和文章缓存。无数据库迁移或赞助配置变更，无需重跑 v3.9.177 的投放脚本。核对顶部第五位和鹈鹕测智第四位图标一致，两处链接和排序保持原样。

v3.9.177 优化前台弹窗、菜单、中转站赞助区和站点对比列表。无数据库迁移。沿用主站常规发布流程，保留 collector-control 和 collector-local 两份 Compose 叠加配置、现有调度、采集隧道与广州 `COLLECTOR_RELEASE=3.9.175`，重建 `api`、`web` 和 `importer`，按文章手册重建缓存。

Web 切换健康后，在主站发布目录执行以下命令。先预览并记录操作，确认 `ad_rank=5`、`relay_rank=4`、`relay_id=34` 后执行带 `--apply` 的步骤。脚本使用 API 容器内已有的管理凭据。仅配置 SglblAPI 的 `relay_hub` 活动（排序 27），并给已有中转站开启赞助标识。保留站点的排序值、官网、检测配置和画作。

```bash
docker cp scripts/configure_sglbl_relay_ad.py ai-price-radar-api-1:/tmp/configure_sglbl_relay_ad.py
docker cp config/sglbl-relay.json ai-price-radar-api-1:/tmp/sglbl-relay.json
docker exec ai-price-radar-api-1 python /tmp/configure_sglbl_relay_ad.py --config /tmp/sglbl-relay.json
docker exec ai-price-radar-api-1 python /tmp/configure_sglbl_relay_ad.py --config /tmp/sglbl-relay.json --apply
```

验收 `/relays` 顶部六张卡等高，第四至第六位依次为 DStar、SglblAPI、LLMPort，SglblAPI 链接保留完整的 `utm_source=pricememo&aff=KbdL`。鹈鹕测智列表第四条为带「赞助」的 SglblAPI，第五条为 DStar。若只完成部分写入，先重新预览确认状态。应用回滚前按记录在管理后台停用本次新建的广告、撤销本次新增的站点赞助标识，保留已有站点和历史数据。

v3.9.176 扩展彩蛋掉落与口令系统支持成品号/独立福利并优化触发与防刷风控：（1）包含 v35 幂等迁移（`scripts/migrate_coupon_account_rewards_v35.py`）：将 `shop_coupons.code` 由 `VARCHAR(64)` 扩容为 `TEXT`（应用层限定 ≤ 1000 字符且 UTF-8 ≤ 1500 字节以安全留在 PostgreSQL B-tree 唯一索引上限内），新增 `shop_coupons.reward_type`（`coupon` / `account`）、`usage_note`、`allow_lucky_drop` 与组合索引 `ix_shop_coupons_reward_drop`，以及 `coupon_campaigns.reward_type`；成品号支持不绑定店铺（显式指定但无法解析的店铺绑定一律返回 400）、保留密码逗号/分号且独立口令严格限定于未绑店成品号库存；（2）重构彩蛋掉落池与防刷风控：支持优惠券与成品号按可配置占比（默认 15%）混抽及成品号独立每日上限（默认 3 个/天）、单账号/单 IP 独立冷却期（上限受 `privacy_log_retention_days` 约束，默认 7 天）、仅限已登录且注册满 5 分钟的用户触发与领取成品号、`claim_token` 绑定 `user_id`/`ip_hash`（5 分钟 TTL）并收紧 PostgreSQL 事务级 advisory lock，且 `user_action_logs` 不记录成品号明文凭证；（3）优化前台触发与长内容展示：首页继续保持静默，非首页改为跨页累计前台可见活跃停留 12 秒且产生真实交互触发（会话最多 4 次、间隔 ≥ 90 秒、60 秒状态缓存随登录态变化自动失效、抽签前与回调后均校验弹窗/浮层空闲与每日配额防止假中奖或浮层抢占），彩蛋弹窗、个人卡包与后台页面完整展示不拆分的长账号串（`break-all` + 可滚动高度上限）与使用说明。切换 API 前须先在临时 PostgreSQL 16 连续执行两次 `python scripts/migrate_coupon_account_rewards_v35.py` 验证幂等，再对生产执行迁移；主站保留两份采集叠加配置、原有调度及广州 `COLLECTOR_RELEASE=3.9.175`，重建 `api`、`web` 和 `importer`，按文章手册重建文章缓存，上线后验收 `/health`、首页 `application-version=3.9.176`、`/api/v1/user/coupons/drop-status` 及后台导入/配置展示。应用回滚不删除 v35 新增列，旧版代码不读取新列，无须回滚 PostgreSQL。

v3.9.175 修复 LDXP `partial_success` 覆盖清扫丢品缺陷与广州节点 `collector-ldxp` Chromium `/tmp` 耗尽崩溃，并补全 Grok 简称（`gro Premium` / `gro Plus` 搭配 `Gro` / `Gro Plus/Premium` 分类）采集与分类：（1）将 `partial_success` 移出 `ShopScanResult.is_successful_scan` 并在 `StateDB` 中加入 `retry_failed` 与 10 分钟退避重试，避免残缺扫描清空该店原有 `matches`；（2）在 `collector/worker.py`、`collector_protocol.py`、`pipeline/collector_jobs.py` 与 `pipeline/publish_catalog.py` 强制 LDXP 剪除仅作用于权威完成状态（`success` / `empty_shop` / `no_match` / `closed`）店铺（`authoritative_shop_tokens_only=True`），防止 `partial_success` 或旧版残缺批次误删主库在售报价；（3）加固 `BrowserShopScanner` 与 `BrowserScanSupervisor`：启动 Chromium 增加 `--disable-crash-reporter`、`--disable-breakpad`、`--disable-gpu`，Linux 下存在 `/dev/shm` 时移除 `--disable-dev-shm-usage`、启动前清理持久目录易失缓存与 Crashpad 转储、无头模式拦截店铺装饰插件（`/plugin/LdShopFx/`、`/plugin/LdMusicPlayer/`）与非验证类图片/媒体/字体、崩溃特征立即重启 Worker 并按每 50 店主动轮换；同时将 `collector/compose.yml` 中 `collector-ldxp` 调整为 `mem_limit: 2560m`、`shm_size: 512m`、`tmpfs /tmp: 512m`；（4）无数据库迁移，改动涉及 `crawler/`、`pipeline/`、`collector/` 与 `apps/api/app/services/classifier.py`，主站按普通流程保留两份采集叠加配置与原有调度并重建 `api`、`source-detector`、`web`、`importer`、`crawler`，同步将广州节点与主站 `COLLECTOR_RELEASE` 升级至 `3.9.175`，完成后等待一轮 LDXP 采集发布验收 `EOD0C39V`（含两个 Muse 成品号及 `gro Premium 4x`）与 `yes` / `KFNRCFGC` / `WOXP888` 恢复完整报价且广州节点不再出现 `/tmp` `FILE_ERROR_NO_SPACE` 崩溃。

v3.9.174 优化中转站「鹈鹕测智」流式采样上限与并发调度，并治理 `/relays` 页面滚动卡顿：（1）将 `apps/api/app/services/relay_pelican.py` 单站流式采样总超时由 180s 提升至 480s（`PELICAN_MAX_TASK_SECONDS = 480`）、单次读/首字等待由 90s 提升至 120s（`PELICAN_REQUEST_TIMEOUT = 120`）、流式原始字节上限由 4 MiB 提升至 8 MiB（`PELICAN_MAX_STREAM_BYTES = 8 MiB`，提取后的 HTML 仍保持 512 KiB 硬上限），解决 `gpt-6.3-astra` 等高细节长输出模型在吐字偏慢中转站（如 SyHub 实测 ~341s、SglblAPI 实测 ~249s）持续撞上 180s 超时红线的问题，同时将 `run_due_pelican_probes` 在 PostgreSQL 下由单线程串行改为受控 4 并发（`PELICAN_CONCURRENCY = 4`，SQLite 默认 1）以缩短整轮小时扫描耗时并保持 `stop_event` 与单站异常隔离；（2）优化 `/relays` 前端滚动流畅度：非交互缩略图在首屏渲染稳定（~520ms）后自动暂停 CSS `@keyframes`、SVG SMIL 与 JS `requestAnimationFrame`（悬停/聚焦单卡即时恢复播放，点击放大弹窗全程 60fps 播放）、将 300+ 独立 `IntersectionObserver` 合并为单一共享观察器并采用滚动静默后分帧（每帧最多 2 张）挂载、缓存 `DOMParser` 视口解析与单一共享 `window.message` 分发、延迟折叠 `<details>` 内 `RelayModelCatalog` 渲染并为中转站卡片与缩略图舞台增加 CSS `contain`。无数据库迁移、采集或检测器改动。沿用 3.9.173 普通主站发布步骤，保留两份采集叠加配置、原有调度及广州采集版本，重建 `api`、`web` 和 `importer`，按文章手册重建文章缓存；上线后核验 `/health`、首页 `application-version`、`/relays` 滚动流畅度/悬停播放/弹窗放大及中转站 SyHub / SglblAPI 鹈鹕测智成功出图。

v3.9.173 新增 Google 专用精简站点地图 `/sitemap-google.xml`（收录首页、产品/品牌/对比报价、中转站、AI 工具及下属页、资讯与文章、全部指南页及申请收录页，保留原 `/sitemap.xml` 不变以继续服务 Bing/百度/IndexNow），在 `/api/v1/catalog/sitemap` 增加 `comparable_offer_count` 以过滤无任何可比报价的商品页，对被排除的店铺、来源及功能页下发 Googlebot 专属 `noindex, follow`，并移除 `robots.txt` 中的 `/*?*page=` 以恢复分页内链发现同时完善各分页路由的 `noindex, follow` 与首页 canonical。无数据库迁移、采集或检测器改动。沿用 3.9.172 普通主站发布步骤，保留两份采集叠加配置、原有调度及广州采集版本，重建 `api`、`web` 和 `importer`，按文章手册重建文章缓存；上线后核验 `/sitemap-google.xml`、`/sitemap.xml`、`/robots.txt`、店铺/来源页 `googlebot` 元标签与分页 `noindex, follow`，并在 GSC 切换提交 `https://ai.pricememo.cn/sitemap-google.xml`。

v3.9.172 升级主站与独立 H5 的交互动效（Bencho 弹簧曲线、分段滑块、复制洗色反馈、平滑手风琴、触发锚定弹层与优惠券边缘流光）及悬浮控件 Apple Liquid Glass 光学毛玻璃（严格限定于移动底部胶囊、浮层菜单、回到顶部、弹窗吸顶栏及鹈鹕画廊透明控制坞，配齐 `prefers-reduced-motion` 与 `prefers-reduced-transparency` 无障碍降级）。纯前端交互升级，无数据库迁移、采集或检测器改动。沿用 3.9.171 普通主站发布步骤，保留两份采集叠加配置、原有调度及广州采集版本，重建 `api`、`web` 和 `importer`，按文章手册重建文章缓存；验收桌面/移动/深浅色下的顶部单行公告栏、首页「更多分类」与搜索建议磨砂层、趋势图居中气泡、底部 5 列玻璃胶囊、登录弹窗滑块对比度、横屏折叠菜单宽度及中转站鹈鹕画廊浮坞。

v3.9.171 将支付宝红包二维码放在主站店铺风险弹窗中央，桌面和手机默认可见。沿用 3.9.170 的普通主站发布步骤和已有运营设置，无数据库迁移。保留生产采集版本、原有调度及两份采集叠加配置。重建 api、web 和 importer，重建文章缓存，检查两端从报价页进入弹窗无需展开即可看到完整二维码，且仍能直接跳转或取消。

v3.9.170 在主站现有第三方店铺风险提示中增加可选的支付宝红包卡片。复用运营设置，无数据库迁移。保留两份采集叠加配置、原有调度、广州采集版本和来源检测服务，仅重建 api、web 和 importer。按文章手册重建缓存。后台在「运营与配置」上传活动二维码并开启展示，核对广告总开关、桌面与手机扫码区域、原店铺链接和今日不再提醒。停用活动时只需关闭独立开关。

v3.9.169 修复异步 LLM 分类仲裁回写与目录发布的锁竞争和全表扫描问题：（1）`classification_arbiter.apply_decision_to_live_offers` 改为先无锁按平台、价格段与标题只读筛选匹配 `offer_id`（后台自动仲裁按精确标题快速匹配，人工确认同类模式在无锁阶段扫描近 14 天同价格段商品），仅在存在命中记录且进入毫秒级写回阶段时才尝试获取 `PUBLICATION_LOCK_KEY`，并在写回前先提交已落定的 `classification_decisions` 记录，消除后台仲裁对主站 CPU/网络与目录发布锁的持续占用；（2）`pipeline/collector_jobs.py` 在目录发布遇到短暂 `ImportLockUnavailable` 时回退任务为 `collected` 延迟至下个调度周期重试，不再将已完成采集的远端批次误判为 `failed`。无数据库迁移，按普通主站流程保留两份采集叠加配置、原有调度与广州 3.9.150，重建 `api`、`web`、`importer`，按文章手册重建缓存，验证新版 `importer` 发布与异步仲裁无冲突运行后恢复调度。

v3.9.168 彻底治理商品错误分类与已无货/已下架商品残留问题：（1）P0 确定性分类器修复（剥离 HTML/script/style、词边界匹配、否定档位与倍率消除、多币种价格异常拦截、灰区信号 `review_reasons`、移除单向审核棘轮、人工改分类重算交付/可比性/指纹、修复 `normalize_stock` 0 库存优先于正向词）；（2）P0 库存与下架修复（修复卡密小店 6h~7d 详情缓存跳过 404 校验漏洞、16688 下架/停售态识别同时保持无数值库存默认有货策略、LDXP DOM 价格解析/去重/0 命中清扫与打烊店铺过滤、Dujiao/Schema.org 单品 404 隔离、公开接口与快照过滤 `unavailable` 与 `closed` 店铺、提醒榜按 `stock_confirm_hours` 失效并显示单条观察时间）；（3）P1 按内容指纹缓存的异步 LLM 灰区分类仲裁（新增 `classification_decisions` 表，后台独立配置且留空自动复用「AI 价格助手」，支持人工确认保存同类模式与灰区队列分页复核）；（4）P2 基于 `offer_clicks` 点击热度的 16688（`offer_probe_requests` + 隔离 `source-detector` 探针，全局队列背压硬上限，不暴露公开前端触发接口）与 LDXP（`hot_ldxp` 定向快刷）分层快刷及限流一键异常反馈（30 分钟内两位独立用户反馈自动降级为库存未知、分类不对触发异步复审）。包含 v34 幂等迁移（`scripts/migrate_classification_and_probes_v34.py`，新增 `classification_decisions`、`offer_probe_requests` 表及 `reports.reporter_hash` 列）：切换 API 前先在临时 PostgreSQL 16 连续演练两次再执行生产迁移。主站保留两份采集叠加配置与原有调度，重建 `api`、`source-detector`、`web`、`importer`、`collector-gateway`（放行 `/api/v1/internal/offer-probes/*`）及 `crawler`，按文章手册重建缓存，并执行新版 `importer` 刷新与公开快照验收。应用回滚不删除 v34 新增表与列。

v3.9.167 将 AI 工具目录、32 个工具独立使用指南、Skills 分类、AI 资讯与教程列表/卡片封面接入主站。列表封面读取正文第一张 Markdown 图片，缺失或无效时使用本地主题插画。新增 Skills 分类查询参数和 33 个 sitemap 地址。无数据库迁移、采集或 detector 改动。按 v3.9.166 普通主站流程，保留两份采集叠加配置、六项调度、广州 3.9.150、IndexNow 与检测服务。重建 api、web、importer，按文章手册重建缓存。检查 AI 工具/Skills/资讯分类、搜索、列表与卡片封面、桌面/手机导航和报价链接。

v3.9.166 取消 Claude、OpenAI、Gemini 专属广告位之间以及通用广告向专属广告位的回填。沿用 3.9.165 主站流程，保留两份采集叠加配置、六项调度、广州 3.9.150、检测服务及 IndexNow 清单。重建 api、web、importer，无数据库结构迁移。按文章手册重建缓存。核对品牌分类、商品页及详情弹窗在无专属投放时不显示广告，原有通用目录和独立来源活动保持正常。

v3.9.165 调整主站商品详情的店铺报价快捷入口、手机首页品牌位置和热门套餐顺序。沿用 3.9.164 主站流程，保留两份采集叠加配置、原有六项调度、广州 3.9.150、检测服务及 IndexNow 清单。重建 api、web 和 importer，无数据库迁移。按文章手册重建缓存。验收两端商品原文与报价跳转、风险提示、品牌与套餐顺序、桌面首页和移动底栏。

v3.9.164 为主站新增链接启用 Bing IndexNow 自动通知。沿用 3.9.163 普通发布流程及两份采集叠加配置，保留原有六项调度、广州 3.9.150、来源检测服务。重建 api、web、importer，按文章手册重建缓存。无数据库结构迁移。由生产 Compose 将已有 INDEXNOW_KEY 同时传给主站 API 和 Web。启用时核对公网 /indexnow-key.txt、/sitemap.xml，在 API 启动约一分钟后按 [SEO_INDEXING.md](SEO_INDEXING.md) 验证首次清单和后续增量。回滚沿用原有流程，保留清单。

v3.9.163 修复中转站鹈鹕测智缩略图和大图重复缩放，按容器宽度显示整张作品。按 3.9.162 主站流程保留两份采集配置、原有调度、广州 3.9.150 和检测服务，重建 api、web 和 importer，再按文章手册重建缓存。无数据库迁移和采集改动。核对列表、卡片、翻页、长时间预览、原始尺寸和自适应切换。

v3.9.162 修正桌面同款店铺数和详情按钮断行。沿用 3.9.161 普通发布流程，保留两份采集叠加配置、广州 3.9.150 和检测服务，重建 api、web、importer 并重建文章缓存。无数据库、采集或分类变动。以多位数店铺报价验证常规桌面、窄桌面、平板及手机。

v3.9.161 统一主站按钮和筛选样式，修复桌面提示与侧栏重叠，调整手机底栏首页与报价快捷入口及纠错提交反馈。按 3.9.151 的普通主站流程重建 api、web 和 importer，保留两个采集叠加配置、原有六项调度、广州 3.9.150 及原检测服务。无数据库迁移、采集和分类变更。重建文章缓存，验收两种主题、桌面提示位置、手机导航及纠错表单。

v3.9.160 区分只售优惠名额与已订阅 Plus，识别代充对买家账号的要求。沿用 3.9.159 主站流程和两份采集叠加配置，重建 api、web、importer、source-detector。保留广州 3.9.150、后台 Jev 配置和商家审核状态，无数据库迁移。按文章手册重建内容，检查首批公开快照中半价名额、成品号及直充商品的分类与价格。

v3.9.159 修正混合类目下明确为 OpenAI Free 和仅提供半价资格的账号，保留已订阅的低价 Plus。按 3.9.158 流程重建 api、web、importer、source-detector，保持原采集配置、Jev 服务端配置和广州 3.9.150 版本。无数据库迁移。按文章手册重建内容，验收新快照中的 Free、Plus 和资格号，同时核对可信价和全部相关报价最低价。

v3.9.158 更新主站首页、目录、提醒、主题、实验室、赞助卡及弹窗，缩短店铺资料编辑遇到锁冲突时的等待。调整共享 Plus 分类规则，并增加后台 Jev 按需复核。无数据库迁移。按 3.9.151 主站流程发布，保留两个采集叠加文件及广州采集版本 3.9.150。重建主站 api、web、importer 和使用共享分类器的 source-detector。仅向主站 API 注入 LLMP_JEV_API_KEY。复核只读，不在采集或发布时调用外部模型。按文章手册重建并检查缓存。核对首页走势、卡密小店来源及移动端赞助卡、主题、报价详情、降价提醒、后台复核。店铺资料并发保存用临时 PostgreSQL 验证。恢复原调度后，检查下一次目录发布中低价 Plus 商品的分类、交付方式及低价提示，保留人工审核和库存。

v3.9.157 优化带搜索词切换来源时的 SQL 计划。仅调整公开查询及超时后恢复行为，不改来源检测、入库和数据库结构，保留广州与主站 COLLECTOR_RELEASE=3.9.150。按 3.9.155 的普通主站流程发布。在浏览器保留搜索词 Plus 切换五个平台和全部来源，核实页面有实际报价、云猫与链动保持独立。超时只自动刷新一次，正常空结果不重试。

v3.9.156 补充优化同一搜索跨页重复扫描。按 3.9.155 的普通主站流程发布，沿用广州和主站 COLLECTOR_RELEASE=3.9.150，采集、入库和数据库结构均未改动。额外检查相同搜索在不同 offset 的报价、库存数、搜索命中摘要、无结果条件及新快照下的刷新。

v3.9.155 优化批量分组、商品卡片、搜索、大店翻页和站点地图。无数据库迁移、采集协议或入库改动。按 3.9.151 的普通主站流程保留广州和主站 COLLECTOR_RELEASE=3.9.150，暂停并恢复原有六项调度。切换 API 后先验证 /api/v1/catalog/sitemap 返回当前快照，再切换 Web。核对 sitemap.xml 中的品牌、商品、来源页及各来源至少两条报价的商品链接。复查批量分页与普通搜索并发时的响应、库存、最低价、报价分组和同店连续分页。按文章手册重建缓存。

v3.9.154 将手机端卡密小店目录赞助卡高度减半，注册按钮移至右侧，保留卡片上的赞助标识。3.9.152 和 3.9.153 均未切换至生产。主站从 3.9.151 直接升级，按下方 3.9.153 的发布和验收流程执行。额外核验 320、375、390 和 430 像素视口下卡片高度不超过 99 像素，申请收录页与桌面卡片保持正常。

v3.9.153 优先展示卡密小店来源，选中时在来源栏下方复用申请收录页的有效赞助卡。标签仅含品牌图标和名称，赞助标识保留在卡片内。3.9.152 已通过 CI，尚未切换。主站从 3.9.151 升级时执行下方 3.9.152 的普通发布流程，广州和主站 COLLECTOR_RELEASE 仍为 3.9.150。核对桌面和手机的来源顺序、品牌和商品筛选、赞助卡链接及切换回其他来源的行为。无数据库和采集变更。

v3.9.152 降低批量目录翻页和店铺查询对交互请求的影响。按下方 3.9.151 的普通主站流程暂停和恢复现有六个定时器，备份后重建 api、web 和 importer。无数据库、采集协议、Worker 或入库逻辑改动，广州版本和主站 COLLECTOR_RELEASE 继续保持 3.9.150。切换前确认主站发布锁已释放、广州任务处于正常采集中或空闲状态，切换后检查续租、文章重建、连续跨页结果、筛选和店铺详情。

v3.9.151 减少来源、店铺和品牌列表自动预取引起的报价查询，品牌页仅在无筛选的情况下读取首个匹配商品来判断是否收录。无数据管道、数据库或 Worker 变更。按普通发布流程暂停并恢复原有效调度（广州 collector-inventory、collector-scan、collector-discover、collector-publish、snapshot-retention 和 backup），保留 collector-control 和 collector-local 叠加文件。重建主站 api、web 和 importer，保留 source-detector、隧道和广州 Worker，COLLECTOR_RELEASE 继续固定在 3.9.150。不得拉起主站备用采集服务。按文章手册重建缓存，核对来源、品牌和店铺页面正常跳转、搜索元数据、实际点击加载与公网错误率。

v3.9.150 修复来源发现遇到 422 后持续提交超大批次、挤占小时采集时间的问题。3.9.149 只做预检，主站从 3.9.148 升级，按下方 3.9.149 双机流程执行，另保存主站备用 crawler 回滚标签并重建该镜像，不在主站启动它。无数据库迁移。两端使用 3.9.150，等待旧任务退出后切换，验证来源发现正常回传，检查按店记录的异常和真实观察时间。

v3.9.149 将广州 HTTP 和浏览器库存采集调为每小时一次，优化发布入库、分类文本处理和主站目录高峰查询，无数据库迁移。按下文和 [COLLECTOR_DEPLOY.md](COLLECTOR_DEPLOY.md) 从同一干净发布 Tag 构建两端。先做好广州 collector、detector 离线预检，确认旧任务全部完成并发布后同步两端 COLLECTOR_RELEASE。暂停并记录当前启用的 collector-scan、collector-inventory、collector-discover、collector-publish、snapshot-retention 和 backup 定时器，等待刷新锁，完成备份。保留 collector-control 和 collector-local 叠加配置，重建主站 API、source-detector、Web、importer 和本地备用 collector-http，不启动本地备用和旧主站采集。安装新版整点和半点 timer，清理已备份的同名临时 hourly.conf，按文章手册重建缓存，分别验收广州两条采集通道、主站唯一发布器、公开快照、摘要和提醒版本，恢复原有效调度。

v3.9.148 在 3.9.147 的发布步骤基础上固定 PostgreSQL 分页中位价只聚合一次。3.9.147 主站候选未上线，从 3.9.146 升级时完整执行下方双机步骤。广州采集协议和 Worker 代码保持 3.9.147，主站 COLLECTOR_RELEASE 与广州 config/release.env 保持一致。主站 API、Web、importer 使用 3.9.148。

v3.9.147 优化报价分页、并发及快照导出，接入广州独立采集节点。无数据库结构变更。主站保留 collector-control 与 collector-local 叠加文件，按 v3.9.146 的调度清单记录并暂停所有原本启用的定时器（含已启用的 collector-inventory），等刷新锁释放，备份数据库、镜像、源码、调度及采集状态。重建 API、source-detector、Web、importer、collector-gateway 和本地备用 collector-http。独立节点按 [COLLECTOR_DEPLOY.md](COLLECTOR_DEPLOY.md) 分阶段验收，不让本地和远程 HTTP worker 竞争同一队列。切换前验证新镜像分页及 600 MiB 内存预算，切换后重建文章缓存并核对完整多来源批次、公开快照、摘要和提醒版本。若采集节点版本独立固定，后续发布沿用已验证的 COLLECTOR_RELEASE，不能自动拉起旧主站采集进程。

v3.9.146 修复发布报价时切换来源平台偶发空列表。无迁移、采集逻辑或检测器变更。主站保留 collector-control 和 collector-local 叠加文件，构建 API、Web、importer 与使用 VERSION 的 collector-http，切换 API、collector-http 和 Web。为避免后台发布或备份阻塞 API 启动，暂停三个基础定时器时一并暂停已启用的 collector-publish、collector-scan、collector-discover、snapshot-retention 和 backup 定时器，记录原状态。确认既有任务已完成并按下文等待刷新锁。切换前复核没有进行中的发布或备份。切换后按 ARTICLE_PUBLICATION.md 重建文章缓存，验证同一筛选条件下切换来源、商品详情和有效空结果，恢复原有定时器。

v3.9.145 修复店铺详情冷查询超时、文章初始 HTML 正文隐藏和搜索标题截断。无数据库迁移或采集逻辑变更。沿用 collector-control 与 collector-local 两个叠加文件，同步构建 API、Web、importer 和跟随 VERSION 的 collector-http，保留现有 detector，不重建 db 或 crawler。切换 Web 后按 ARTICLE_PUBLICATION.md 重建文章缓存并等待队列清空，检查店铺详情、无脚本文章正文和含数字的搜索标题，然后恢复调度。

v3.9.144 无数据库结构迁移及 `crawler/`、`shared_http/` 变更，包含零 UI 影响的前端 SEO 卫生优化（正文 Markdown 标题降级为 `h2..h5` 并通过 `.md-h1` 保持多品牌站视觉一致、`<title>` 60 字以内与代理对安全截断、全站 65–155 字 `<meta description>`、`/account` 与筛选 `/skills` `noindex`、规范 `/relays` 链接及共享来源商品索引阈值）以及商品分类器与重分类自动审核修复（Muse 成品号 CDK、Gemini Pro/Ultra 5x/20x 与多规格 SKU 后缀、ChatGPT Pro 50x、词边界 `oai`、`x平台`、`需要手机接码`/`充你的号`、低置信度升级自动通过及人工撤回 `manual_unapproved` 持久化）。主站部署时 **Compose 必须同时叠加 `-f docker-compose.collector-control.yml -f docker-compose.collector-local.yml`**，同步构建并切换 `api`、`source-detector`、`web`、`importer` 与 **`collector-http`**（因 `.env` 清空 `COLLECTOR_RELEASE` 后调度器默认按 `VERSION` 下发任务，必须确保 `collector-http` 与主站同版本；不重建 `db` 与 `crawler`）。切换后先用新 `api` 镜像执行 `scripts/reclassify_account_offers.py` 预览并重分类、触发一次新版非 LDXP 采集发布完成目录刷新，再重建历史文章缓存、核验线上 SEO/页面渲染与纠错单状态，全部通过后恢复既有 systemd timer。

v3.9.143 增加站内文章视频按需播放和提示词自动换行，无数据库、采集或检测逻辑改动。按标准流程构建 API、Web、importer，保留主站的 collector-control 和 collector-local 两个叠加文件及既有调度。首次启动新版 Web 前，按 ARTICLE_PUBLICATION.md 将已核对的公开原片、播放版、封面及分镜图安装到持久目录 `data/article-media`，目录 755、文件 644，后续发布保留。Web 切换后重建历史文章缓存，确认队列清空并验证视频分段读取。旧版 Web 将封面作为普通链接显示。

v3.9.142 无数据库结构迁移及 `shared_http/` 变更，支持将 16688 及全部非 LDXP 采集（`acg_faka`、`dujiao_next`、`schema_org`、`woocommerce`、`merchant_json`）与 16688 安全检测直接迁回主站运行：（1）新增纯 Python HTTP 采集镜像 `collector/Dockerfile.http`（无 Playwright/浏览器、UID 10002、只读根文件系统）与 `docker-compose.collector-local.yml` 叠加文件，仅连接 `detector_control`（internal）与 `detector_egress`（复用主站 `nftables` 出站白名单），与 `source-detector` 共享 `./data/collector-rates:/rates` 执行统一 16688 单 IP 限速与 15 分钟 403/429 冷却，支持本地缓存（默认 `COLLECTOR_16688_CACHE_SECONDS=5400` 保持在 `STOCK_CONFIRM_HOURS=3` 确认窗口内）且完全不抢占 LDXP `.refresh.lock`；（2）在 `detector/worker.py` 与 `pipeline/connectors/platform_16688.py` 将 16688 官方单次响应上限由 5 MiB 放宽至 10 MiB（任务预算 24 MiB，非 16688 来源保持 1 MiB 严格限制）以收录大型 16688 店铺；（3）在 `pipeline/publish_catalog.py` 允许携带最新 `kmdian` 的非 LDXP 批次安全跨越中途独立 `kmdian` 快照，避免长周期单 IP 16688 采集被冲突拦截。主站切换时先预建 `data/collector-http` 与 `data/collector-rates`（属主 `10002:10002`、权限 `0700`），调整 `.env` 为 `DETECTOR_16688_ON_ORACLE=false`、`DETECTOR_SCOPE=all` 并清空 `COLLECTOR_RELEASE`，停用故障的 `ai-price-radar-collector-tunnel.service`，Compose 命令叠加 `-f docker-compose.collector-local.yml` 重建并启动 `api`、`source-detector`、`web`、`importer`、`collector-http`（不重建 `db` 与 `crawler`，保留 `-f docker-compose.collector-control.yml`）。

v3.9.141 无数据库结构迁移及 `crawler/`、`shared_http/` 变更，包含三项店铺收录与采集调度稳定性修复：（1）修复 `detector/qualify.py` 与 `detector/worker.py` 在候选 URL 超过 300 字符时向 `/api/v1/internal/source-candidates/{id}/result` 反复提交超长 `detected_source_key` 导致 422 死循环的问题，并对意外 422 兜底降级为一次 `validation_failed`；（2）在 `pipeline/collector_jobs.py` 为主站本地 `kmdian`（卡密小店）增加独立同步回退，当有新的 `submitted`/`approved` 卡密小店申请或距上次同步超过 1 小时且无远端 Oracle 包待发布时自动携带当前目录发布并核销申请，不再被 Oracle 离线阻塞；（3）在 `scripts/refresh_remote.sh` 中让 `ldxp-only`/`scan`/`discover`/`full` 等待当前 `inventory` 批次释放 `.refresh.lock`（`flock -w 3600`），避免 2 分钟高频 `inventory` 饿死 6 小时 `refresh` 扫描。主站按标准流程暂停定时器、备份回滚点并重建 `api`、`source-detector`、`web`、`importer`（不重建 `db` 与 `crawler`、保持 `COLLECTOR_RELEASE=3.9.136` 且保留 `-f docker-compose.collector-control.yml`），切换后核验 `source-detector` 消除 422 循环及 `importer` 正常发布后再恢复全部既有 systemd timer。

v3.9.140 包含 v33 中转站「鹈鹕测智」数据库迁移（`scripts/migrate_relay_pelican_v33.py`，新增 `relay_stations.next_pelican_at` 可空列及 `relay_pelican_results` 表），用每小时采样的「鹈鹕骑自行车 2D SVG 动画」画作评测替换旧糖果题，常规探活切为 `cache-v2` 固定长前缀短回复以保留 24h 非零去极值缓存率与首字 P50，并在 `/relays` 卡片直接展示隔离沙箱缩略图条与原生 `<dialog>` 放大预览，管理后台新增手动「画图测智」按钮。无 `crawler/`、`pipeline/`、`shared_http/` 变更。切换 API 前使用新 API 镜像只读挂载源码，先在临时 PostgreSQL 16 连续执行两次 `python scripts/migrate_relay_pelican_v33.py` 验证幂等，再对生产执行迁移；主站按标准流程暂停定时器、备份回滚点并重建 `api`、`web`、`importer`（不重建 `db` 与 `crawler`、保持 `COLLECTOR_RELEASE=3.9.136` 且命令保留 `-f docker-compose.collector-control.yml`）。应用回滚不删除 v33 新增列与表，旧版代码不读取它们，无须回滚 PostgreSQL。

v3.9.139 无数据库结构迁移及 `crawler/`、`pipeline/`、`shared_http/` 变更，统一桌面端报价目录多行赞助卡片高度（移除首位细条覆盖并启用 `grid-auto-rows: 1fr`，确保首位 Sidrune AI 与下方 LLMPort / DStar 卡片等高对齐），并修复后台「广告栏位」滚动长表后点击编辑按钮表单在顶部视口外展开看似无响应的问题（补齐 `adFormRef` 自动滚入视口、聚焦标题输入及当前行高亮）。主站按标准流程暂停定时器、备份回滚点并重建 `api`、`web`、`importer`（不重建 `db` 与 `crawler`、保持 `COLLECTOR_RELEASE=3.9.136` 且命令保留 `-f docker-compose.collector-control.yml`），切换后核验 `/products` 上下两行等高对齐及 `/admin` 广告编辑滚动聚焦，确认无异常后再恢复全部既有 systemd timer。

v3.9.138 无数据库结构迁移及 `crawler/`、`pipeline/`、`shared_http/` 变更，放开不选分类的 `/products` 报价目录将首位赞助商 Sidrune AI 排在第一展示（同时保持 `/brands/claude` 专属 Sidrune AI 且不串入 OpenAI/Gemini 等其他品牌分类），并为单卡目录赞助与三卡组首位赞助新增全宽横条 VIP 排版避免切换品牌抖动与三卡缺口。主站按标准流程暂停定时器、备份回滚点并重建 `api`、`web`、`importer`（不重建 `db` 与 `crawler`、保持 `COLLECTOR_RELEASE=3.9.136` 且命令保留 `-f docker-compose.collector-control.yml`），切换后核验 `/products`（Sidrune AI 首位 + LLMPort/DStar）、`/brands/claude`（Sidrune AI 专属）、`/brands/openai` 及移动端与深色模式后再恢复全部既有 systemd timer。

v3.9.137 无数据库结构迁移及 `crawler/`、`pipeline/`、`shared_http/` 变更，仅包含前端报价目录赞助卡视觉强化（移除 `.directory-sponsor .sponsor-compact` 灰白覆盖以保留 LLMPort / DStar / Sidrune AI 品牌色背景、3px 左侧色条与实色 CTA、升级堆叠宽标题排版、补齐 LLMPort 与 DStar 深色模式对比度）。主站按标准流程暂停定时器、备份回滚点并重建 `api`、`web`、`importer`（不重建 `db` 与 `crawler`、保持 `COLLECTOR_RELEASE=3.9.136` 不变且部署命令保留 `-f docker-compose.collector-control.yml`），切换后核验 `/health`、首页 `application-version`、百度验证文件、`/products`、`/brands/openai`、`/brands/claude`、`/products/chatgpt-plus` 与 `/relays` 的桌面/移动端/深色模式展示后再恢复全部既有 systemd timer。

v3.9.136 无数据库结构迁移，包含两项采集频率提速改动（含 v3.9.135）：（1）主站大陆 IP 零滑块 LDXP 刷新将 `inventory` 默认批次由 25 提到 150、`ai-price-radar-inventory.timer` 改为 `OnUnitInactiveSec=2m`（~70 分钟完成全部 ~442 家有命中店铺全量刷新），`ai-price-radar-refresh.timer` 调至每 6 小时；（2）Oracle 16688 与非 LDXP 采集新增 `COLLECTOR_16688_PROXY_POOL_FILE`（已加白公开 IPv4 代理池，保持固定 IP CONNECT、完整 TLS 校验证书与官方域名隔离）、分代理 IP 限速与全局 403/429 冷却、`COLLECTOR_HTTP_WORKERS` 并发 HTTP 采集、`COLLECTOR_16688_CACHE_SECONDS` 可配置缓存、`collector/compose.16688-pool.yml`、`collector_firewall.py --http-proxy-file` 与 30 分钟 `ai-price-radar-collector-scan.timer`。主站按标准流程重建 `api`、`source-detector`、`web`、`importer`、`crawler`（因 `shared_http/` 有变更），安装更新后的 systemd timer，并等当前 Oracle 批次发布后同步切换 Oracle 至 `COLLECTOR_RELEASE=3.9.136`（启用 `compose.16688-pool.yml` 与 `--http-proxy-file`）。

v3.9.135 无数据库结构迁移及 `crawler/`、`pipeline/`、`collector/` 逻辑变更，优化主站大陆 IP 零滑块 LDXP 库存刷新节奏：`scripts/refresh_remote.sh` 的 `inventory` 批次上限从固定 25 家改为 `${INVENTORY_SCAN_LIMIT:-150}`，`ai-price-radar-inventory.timer` 改为 `OnUnitInactiveSec=2m` 连续轮询（`TimeoutStartSec=90m`，~70 分钟完成全部 ~442 家有命中店铺全量刷新），`ai-price-radar-refresh.timer` 调整为每 6 小时扫描未命中/新候选（`00/6:15:00`）以消除刷新锁争抢。主站按标准流程部署并安装更新后的 `ai-price-radar-inventory.{service,timer}` 与 `ai-price-radar-refresh.timer`；Oracle 非 LDXP 采集节点继续保持 `COLLECTOR_RELEASE=3.9.134` 与 `COLLECTOR_LDXP_ENABLED=false`（仅启动 `collector`、`detector`、`egress`、`egress-gateway`）。

v3.9.134 无数据库结构迁移，包含两块同步上线内容：（1）公开目录与前端：引入 `STOCK_CONFIRM_HOURS`（默认 3 小时）库存确认窗口将超时未确认现货标为 `待确认`（不计入有货数与主最低价）、同款展开店铺列表按有货优先再按价格排序并展示单店确认时间、搜索 5 层相关度排序（过滤否定/附赠语境、品牌词降权辅助商品）以及按搜索词+位置纠偏的同层点击权重；（2）采集与网关：`collector-gateway.Caddyfile` 过滤 Worker 密钥日志、发布命令统一包含 `-f docker-compose.collector-control.yml`、拆分 Oracle `ldxp` 独立采集通道（`collector-ldxp` 与 `ai-price-radar-collector-inventory.timer`）并支持多代理并行刷新（`collector/compose.ldxp-lanes.yml` 与 `collector_firewall.py --ldxp-proxy-file`），卡密小店仍留主站。主站按标准流程重建 `api`、`source-detector`、`web`、`importer`、`collector-gateway` 并确认 `api` 位于 `ai-price-radar_collector_gateway`；Oracle 同步更新至 `COLLECTOR_RELEASE=3.9.134`、迁入 `ldxp_crawler.db` 并在完成人机验证后启用 `COLLECTOR_LDXP_ENABLED=true` 与 `ai-price-radar-collector-inventory.timer`、停用主站旧 `inventory`/`refresh`/`discover` 定时器。

v3.9.133 无数据库结构迁移及 `crawler/`、`shared_http/` 变更，上线移动端底部 5 Tab（新增「工具」与 `/tools` 聚合页）、竖屏隐藏顶栏 `≡` 折叠菜单、移动端 3 行紧凑报价卡片重构、公开目录与快照过滤 `price <= 0` 报价，以及商品分类规则修复与 `reclassify_account_offers.py --include-manual` 选项。按标准流程暂停定时器、备份回滚点并重建 `api`、`source-detector`、`web`、`importer`（不重建 `db`、保持既有 `COLLECTOR_RELEASE` 不变）；切换服务并核验 `/health` 与首页 `application-version` 后，使用新 `api` 镜像运行 `scripts/reclassify_account_offers.py --published-only` 预览并按核对结果重分类在售商品、同步刷新公开快照，确认公网无 `¥0.00` 报价且移动端 5 Tab、`/tools` 与 3 行报价卡正常渲染后恢复全部既有 systemd timer。

v3.9.132 无数据库迁移、`pipeline/`、`crawler/` 或 `shared_http/` 变更，隐藏移动端 `/relays` 顶部冗余的 6 行商品品牌切换区（桌面端保留不变），让中转站内容首屏直出。按标准流程暂停定时器、备份回滚点并重建 `api`、`web`、`importer`（不重建 `db`、保持既有 `COLLECTOR_RELEASE` 不变），切换后验证 `/health`、首页 `application-version`、百度验证文件及移动端与桌面端 `/relays` 渲染，确认无异常后恢复全部既有 systemd timer。

v3.9.131 无数据库迁移、`pipeline/`、`crawler/` 或 `shared_http/` 变更，上线移动端 App 式底部四 Tab 导航（`报价`/`中转站`/`实验室`/`我的`）、顶栏精简 `收录` 入口、折叠抽屉去重与横屏降级兜底、未登录 `/account` 本地工具聚合页及移动端半高紧凑报价卡片。按标准流程暂停定时器、备份回滚点并重建 `api`、`web`、`importer`（不重建 `db`、保持既有 `COLLECTOR_RELEASE` 不变），切换后验证 `/health`、首页 `application-version`、百度验证文件及移动端首页、报价目录、`/account` 与 `/relays` 渲染，确认无异常后恢复全部既有 systemd timer。

v3.9.130 无数据库迁移与 `crawler/`、`shared_http/` 变更，新增可解释店铺信号（`店铺信号`）、商品分类精度修复与回归集、订阅 vs API 月费用计算器（`/tools/cost-calculator`）、自动生成价格周报（`/reports`、`/reports/[week]` 与 `/articles` 联动）、匿名一键降价提醒及 Web Locks 云端同步、中转站近 30 天健康与故障时间线，以及多项移动端与桌面端体验修复。按标准流程暂停定时器、备份回滚点并重建 `api`、`source-detector`、`web`、`importer`（不重建 `db`、保持既有 `COLLECTOR_RELEASE` 不变）；切换后验证 `/health`、首页 `application-version`、百度验证文件以及 `/tools/cost-calculator`、`/reports`、`/articles`、`/relays`、`/shops/{token}` 与 `/products/chatgpt-pro-100`，确认无异常后恢复全部既有 systemd timer（新分类规则将在下次 `importer` 目录发布时自动生效）。

v3.9.129 包含 v32 索引性能迁移（`scripts/migrate_perf_indexes_v32.py`，使用 `CREATE INDEX CONCURRENTLY` 创建 `offer_history (offer_id, currency, observed_at) INCLUDE (price, stock_status)` 覆盖索引与 `offer_clicks (offer_id, created_at)` 复合索引、刷新表统计并支持 `--reindex-offers` 零锁表回收 `offers` 索引膨胀），无表结构增删列及 `pipeline/`/`crawler/` 逻辑改动；同步落盘中转站图标 15 分钟负缓存与超时收紧、搜索单次扫描与预解析 ID、`/api/v1/offers/activity` 与 `/api/v1/shops/{token}` 轻量化缓存以及 `deploy/ai.pricememo.cn.Caddyfile` 防爬虫规则。切换 API 前先在临时 PostgreSQL 16 连续执行两次 `python scripts/migrate_perf_indexes_v32.py` 验证幂等，再对生产执行 `python scripts/migrate_perf_indexes_v32.py --reindex-offers`，随后按标准流程重建并切换 `api`、`source-detector`、`web`、`importer`（不重建 `db`、保持既有 `COLLECTOR_RELEASE` 不变）。应用回滚不删除 v32 新增索引，旧版代码兼容运行，无须回滚 PostgreSQL。

v3.9.128 无数据库迁移、`pipeline/` 或爬虫镜像改动，聚焦生产 API 并发防活锁（事件循环异步公开请求闸门与队列上限、AnyIO 线程池与 PostgreSQL 连接池配额对齐、语句与空闲事务超时、非阻塞 async `/health`、CORS 外层包装以及中转站外呼前释放事务）、公开读查询减重与快照分代缓存（列表读 defer `raw_json` / `description_text`、合并窗口函数与重复统计查询、`/api/v1/meta` 批量配置查询与代次防脏回填缓存）及爬虫筛选参数防扩散（`robots.txt` 筛选规则、筛选链接 `rel="nofollow"`、筛选页 `robots: { index: false, follow: false }`）。按标准流程暂停定时器、备份回滚点并重建 `api`、`source-detector`、`web`、`importer`（不重建 `db`、保持既有 `COLLECTOR_RELEASE` 不变，普通 API/Web 发布无需等待完整爬虫刷新），切换后验证 `/health`、`/robots.txt` 与接口延迟后再恢复全部既有 systemd timer。

v3.9.127 无数据库迁移与爬虫镜像改动，仅修复 `pipeline/connectors/kmdian.py` 在商品详情接口遇到封禁/限交易商家或已下架单品返回业务性 404 时中止整批卡密小店同步的问题。按标准流程暂停定时器、备份回滚点并重建 `api`、`web`、`importer`（保持既有 `COLLECTOR_RELEASE` 不变），切换后使用新 `importer` 完成一次包含 `kmdian` 的刷新发布门禁，验证 `/api/v1/meta` 恢复 `卡密小店` 来源标签与新鲜报价后再恢复全部既有 systemd timer。

v3.9.126 包含 v31 数据库迁移（`raw_products.description_text` 纯文本描述搜索列、批量回填与 PostgreSQL `pg_trgm` GIN 索引）及 `pipeline` 导入同步写入 `description_text` 改动。切换 API 前使用新 API 镜像只读挂载源码，先在临时 PostgreSQL 16 连续执行两次 `python scripts/migrate_search_description_v31.py` 验证幂等与中文 JSON 解码回填，再对生产执行迁移；同步重建 `api`、`web`、`importer`、`source-detector` 并完成一次完整刷新门禁。发布期间同时暂停已有的 `ai-price-radar-snapshot-retention.timer`（若存在）。应用回滚不删除 v31 新增列与索引，旧版代码不读取新列，无须回滚 PostgreSQL。

v3.9.124 无数据库、crawler 或 pipeline 变更。按 STORAGE_MAINTENANCE.md 安装快照清理 service/timer，公开快照只保留 24 小时，当前目录与警报引用始终保护。首次运行先预览并核对当前快照，恢复原有调度后再启用每 15 分钟的清理任务。发布期间同时暂停已有的 snapshot-retention.timer（若存在）。

v3.9.123 包含 v30 数据库迁移（新增 `user_totp_entries` 表及 `shops.custom_name` / `shops.description`、`source_intakes.submitted_by` / `source_intakes.shop_description` 字段）与 `pipeline` 导入保留自定义店名改动。切换 API 前使用新 API 镜像只读挂载源码，先在临时 PostgreSQL 16 连续执行两次 `python scripts/migrate_user_2fa_and_selfservice_v30.py` 验证幂等，再对生产执行迁移；同步重建 `api`、`web`、`importer`、`source-detector` 并完成一次完整刷新门禁。应用回滚不删除 v30 新增表与字段，旧版代码不读取新字段，无须回滚 PostgreSQL。

v3.9.122 增加历史公开快照的 gzip 存储读取，原 JSON URL 与解压后字节保持一致，无数据库迁移和采集发布流程变更。先切换并验证 API，再按 STORAGE_MAINTENANCE.md 压缩历史文件。回滚到更早 API 前须恢复历史 `.json` 文件。源码备份排除 `apps/web/public/data`，它是独立的持久公开数据卷，不是源码。

v3.9.120 无数据库迁移：按 ARTICLE_PUBLICATION.md 配置独立 CONTENT_REVALIDATE_KEY（API/Web 相同，至少32个可打印非空白ASCII字符），CONTENT_WEB_URL=http://172.18.0.4:3000。
切换 Web 后通过管理接口 `/api/v1/admin/skill-publications/rebuild` 排队生成历史文章，等待 `/api/v1/admin/skill-publications` 的 pending 清空。
执行 DStar 赞助配置脚本前保存其要求的独立备份，核对首页第三、中转站第四与 OpenAI/Gemini 局部多卡片顺序。保持四个品牌站停机。

v3.9.114 将 16688 官方域名切换为 www.16688.store，无表结构变化。按 COLLECTOR_DEPLOY.md
同步更新主站 API、importer、crawler、两地 detector、Oracle collector 及 egress-gateway；保留已上线 v3.9.110 的代理和六小时缓存。等待当前采集批次发布结束后，
同步两端 COLLECTOR_RELEASE=3.9.114。暂停检测、发现及发布写入，备份后使用新 API 镜像只读挂载源码，
先运行 `python scripts/migrate_16688_domain.py` 预览，再以 `--apply` 执行数据迁移。
先在临时 PostgreSQL 连续执行两次并验证幂等；身份冲突必须停止，不能合并或删除审核记录来绕过检查。
迁移只更新精确官方域名的 URL 与候选标识，保留店铺/商品 ID、价格、观察时间和审核状态。
切换后验证新域名申请分流、真实店铺检测、全量联合发布以及 API/静态快照中不再有旧域名商品链接，
停止 Oracle 代理栈后，用现有私有订阅和 configure_collector_proxy.py 更新 TLS SNI 的两个允许域名为 16688.store/www.16688.store，保留原密钥、选点和隔离状态；验证配置后按 systemd 原有防火墙依赖启动。
再恢复原定时器。回滚时保留迁移后的数据，仅回退镜像会使旧采集器不支持新域名，
应暂停 16688 采集并前向修复，不能恢复整库或把旧域名重新设为线上入口。

v3.9.109 增加卡密小店自动收录及商品图文详情。切换 API 前用新 API 镜像只读挂载发布源码，执行
`python scripts/migrate_kmdian_intakes_v29.py`，先在临时 PostgreSQL 16 连续执行两次。
本次仅扩展 source_intakes 的平台约束，不修改现有数据。官方卡密小店申请直接等待主站完整平台 API 校验，
不把平台 Key 交给通用 detector 或甲骨文 Worker；保留现有 COLLECTOR_RELEASE。
私有详情缓存使用现有采集结果目录（collector 发布）或 `data/kmdian-details`（Compose/完整刷新脚本），
后者须由 uid/gid 10001 所有、权限 0700。缓存按来源更新时间校验；已完成批次 6 小时刷新，
未完成批次最多保留 7 天以便断点续跑，商品消失后清理。超预算保留进度，不发布半批结果。
切换后使用新的 importer 完成一轮 Oracle 全量结果与主站卡密小店的联合发布，核验新申请状态和商品文字/图片。
应用回滚前若已有 kmdian 类型申请，应在备份后将其 source_type 转为 other、保留 detected_platform 和审核状态，
以便旧版本的平台约束能读取；不可恢复整库或重启数据采集以绕过发布门禁。

v3.9.103 无数据库迁移，修复 16688 收录检测仍走主站的问题。按 COLLECTOR_DEPLOY.md 同时升级 API、两地 detector 并配置 scope；保持 LDXP 浏览器在主站，Oracle collector 与 detector 同时运行。完成目标申请的真实检测、入库和公开报价验收后恢复原定时器状态。

独立采集版本 v3.9.93 包含 v28 `collector_jobs` 表迁移，切换 API 前使用新 API 镜像和只读源码挂载执行
`python scripts/migrate_collectors_v28.py`，先在临时 PostgreSQL 16 连续运行两次。采集节点部署、私有网关、网络隔离、隧道及调度切换按 [COLLECTOR_DEPLOY.md](COLLECTOR_DEPLOY.md) 验收。
`COLLECTOR_ENABLED` 仅在私有通道与采集状态迁移完成后开启。切换后主站旧扫描命令改为 `scripts/collector_schedule.py` 入队，发布器 timer 独立消费已完成结果；原 source-detector 停止，迁往甲骨文。日常应用升级必须保持 `COLLECTOR_RELEASE` 与远端 Worker 镜像一致，避免跨版本领取任务。
首次切换还需按 COLLECTOR_DEPLOY.md 将既有 SQLite/配置文件审批一次性导入主库；其后所有外部来源均带主库 intake ID，发布事务会锁定并复核审批，停用旧的文件审批入口。

群主动推送版本包含 v27 新表迁移：切换 API 前使用该 Release 镜像运行
以下命令执行源码包内的迁移脚本；`scripts/` 不在镜像内，必须只读挂载发布源码目录：

```bash
docker run --rm --network ai-price-radar_default --env-file .env \
  -v "$PWD:/workspace:ro" -w /workspace ai-price-radar-api \
  python scripts/migrate_qq_groups_v27.py
```

先在临时 PostgreSQL 16 连续执行两次确认可重复运行，再迁移生产。
本次同时修改快照发布流程，须按下文完成完整刷新门禁，并重建 API、Web 和 importer。
群内由群主/管理员发送「开启群推送」或在 QQ 机器人资料页开启通知后生效；迁移不自动订阅已有群。

这是 `ai.pricememo.cn` 的唯一标准部署流程。生产主机为 `pricememo-prod`，运行目录为 `/opt/ai-price-radar-v3`；主机没有 Git 和 Node.js，因此源码来自 Release Tag，Next.js standalone 必须在本机生成。

## 原则

多品牌发布同时遵循 [MULTI_BRAND_DEPLOY.md](MULTI_BRAND_DEPLOY.md)。
v3.9.71 可用性修复同时遵循 [PRODUCTION_AVAILABILITY.md](PRODUCTION_AVAILABILITY.md)，无数据库迁移。
v3.9.61 的 v26 迁移须在临时 PostgreSQL 16 连续演练两次；
切换 API 前运行 scripts/migrate_multi_brand_v26.py，部署后完成一次完整快照发布。

- 只部署已发布且 CI 通过的 Tag，生产源码、API、Detector、Pipeline 和 Web 必须来自同一提交。
- 先暂停定时器，再等待当前刷新锁一次；部署完成前不要恢复定时器。
- 按改动范围重建服务：普通发布重建 `api`、`web` 和执行完整目录发布的 `importer`，来源检测或收录路由变更同时重建 `source-detector`，邮件代码变更同时重建 `notification-worker`，`crawler/` 或 Crawler Dockerfile 变更必须重建 `crawler`。`shared_http/` 变更必须同时重建 `source-detector`、`crawler` 和 `importer`。不重建 `db`，无迁移版本不得执行数据库结构操作。
- 部署前只做一次 PostgreSQL 备份，并保留旧 API/Web 镜像和旧源码包。
- 普通 API/Web 发布不等待完整爬虫刷新。只有改动 `crawler/`、`pipeline/` 或数据库结构时，才把一次完整刷新作为部署门禁。

## 1. 发布前检查

在仓库根目录确认工作区干净、Tag 指向当前提交，并完成完整门禁：

```powershell
$Tag = "vX.Y.Z"
$Version = $Tag.TrimStart("v")
$Stamp = Get-Date -Format "yyyyMMdd_HHmmss"

if (git status --porcelain) { throw "Working tree is not clean" }
if ((git rev-parse HEAD) -ne (git rev-list -n 1 $Tag)) { throw "HEAD does not match $Tag" }

Push-Location apps/api
python -m pytest -q
Pop-Location

npm --prefix apps/web ci
npm --prefix apps/web run typecheck
```

## 2. 暂停调度并创建回滚点

先停止三个 timer。若刷新锁忙，只等待当前任务；15 分钟仍未释放就中止部署并排查，不要强杀任务。

```bash
ssh pricememo-prod '
  systemctl stop \
    ai-price-radar-inventory.timer \
    ai-price-radar-refresh.timer \
    ai-price-radar-discover.timer

  deadline=$((SECONDS + 900))
  until flock -n /opt/ai-price-radar-v3/data/crawler/.refresh.lock -c true; do
    if (( SECONDS >= deadline )); then
      echo "refresh lock did not clear within 15 minutes" >&2
      exit 1
    fi
    sleep 5
  done

  cd /opt/ai-price-radar-v3
  bash scripts/backup_postgres.sh
'
```

然后保存旧源码和镜像。回滚名称必须带 `$Stamp`，部署记录中保留该值。

```bash
# 在服务器执行；将 STAMP 替换为本次值
cd /opt/ai-price-radar-v3
umask 077
tar -czf "backups/source_pre_deploy_STAMP.tar.gz" \
  --exclude=./backups --exclude=./data \
  --exclude=./apps/web/node_modules --exclude=./apps/web/public/data --exclude=./.env .
gzip -t "backups/source_pre_deploy_STAMP.tar.gz"

docker image tag "$(docker inspect -f '{{.Image}}' ai-price-radar-api-1)" \
  "ai-price-radar-api:rollback-STAMP"
docker image tag "$(docker inspect -f '{{.Image}}' ai-price-radar-web-1)" \
  "ai-price-radar-web:rollback-STAMP"

# 已经部署 source-detector 时执行；首次部署没有旧容器，记录为“不适用”
docker image tag "$(docker inspect -f '{{.Image}}' ai-price-radar-source-detector-1)" \
  "ai-price-radar-source-detector:rollback-STAMP"

# 本次改动 crawler/ 或 Crawler Dockerfile 时执行
docker image tag "$(docker image inspect -f '{{.Id}}' ai-price-radar-crawler:latest)" \
  "ai-price-radar-crawler:rollback-STAMP"
```

## 3. 本机构建并上传

必须注入生产 API 地址；构建后确认客户端静态文件不含 `http://localhost:8000`。

```powershell
$env:NEXT_PUBLIC_API_BASE_URL = "https://ai.pricememo.cn"
$env:NEXT_PUBLIC_SITE_NAME = "AI Price Memory"

# 启用支持作者功能时，这三项是公开的构建时配置，不是密钥。
$env:NEXT_PUBLIC_SUPPORT_ENABLED = "true"
$env:NEXT_PUBLIC_SUPPORT_WECHAT_QR_URL = "https://ai.pricememo.cn/support/wechat.jpg"
$env:NEXT_PUBLIC_SUPPORT_ALIPAY_QR_URL = "https://ai.pricememo.cn/support/alipay.jpg"
# 可选：替换为真实 ID 后启用 GA4 页面浏览和 AI 引荐事件；不启用时保持为空。
# $env:NEXT_PUBLIC_GA_MEASUREMENT_ID = "G-XXXXXXXXXX"

# 百度文件验证材料不进入 Git；每次发布都必须从本机单独上传。
$BaiduVerificationFile = Join-Path (Get-Location) "seo\baidu_verify_codeva-27l7NEdkV0.html"
if (-not (Test-Path -LiteralPath $BaiduVerificationFile -PathType Leaf)) {
  throw "Missing Baidu verification file: $BaiduVerificationFile"
}
$BaiduVerificationName = Split-Path -Leaf $BaiduVerificationFile
$BaiduVerificationHash = (Get-FileHash -LiteralPath $BaiduVerificationFile -Algorithm SHA256).Hash
Write-Output "Baidu verification file: $BaiduVerificationName ($BaiduVerificationHash)"

# Next.js bakes rewrites() into routes-manifest.json at build time, so the
# internal API base must be set here. The web container reaches the API as
# `api:8000` on the compose network; without this the fallback would point at
# the web container itself and /api/* proxying would fail.
$env:INTERNAL_API_BASE_URL = "http://api:8000"
npm --prefix apps/web run build

if (rg -a -l "http://localhost:8000" apps/web/.next/static) {
  throw "Production client bundle contains localhost API URL"
}

$Source = "$env:TEMP\ai-price-radar-$Version-source-$Stamp.tar.gz"
$Web = "$env:TEMP\ai-price-radar-$Version-web-$Stamp.tar.gz"

git archive --format=tar.gz --prefix="ai-price-radar-$Version/" --output=$Source $Tag
tar -czf $Web -C apps/web .next/standalone .next/static
Get-FileHash $Source,$Web -Algorithm SHA256

scp $Source "pricememo-prod:/tmp/"
scp $Web "pricememo-prod:/tmp/"
scp $BaiduVerificationFile "pricememo-prod:/tmp/$BaiduVerificationName"
scp "C:\Users\59908\Pictures\wechat.jpg" "pricememo-prod:/tmp/wechat.jpg"
scp "C:\Users\59908\Pictures\alipay.jpg" "pricememo-prod:/tmp/alipay.jpg"
```

## 4. Staging 校验、构建和切换

在独立 staging 目录校验 SHA-256、解包、复制生产 `.env`，运行 `production_preflight.py` 和 Compose 配置检查。全部通过后才覆盖运行目录。

```text
1. sha256sum -c 检查两个上传包
2. 解压源码到 /opt/ai-price-radar-staging-$Stamp
3. 解压 .next/standalone 和 .next/static
4. 将 `/tmp/baidu_verify_codeva-27l7NEdkV0.html` 安装到 `/opt/ai-price-radar-staging-$Stamp/apps/web/public/baidu_verify_codeva-27l7NEdkV0.html`，权限 `644`；确认其 SHA-256 与本机 `$BaiduVerificationHash` 一致。该文件必须位于 Web 镜像的 `public` 根目录，不能放到 `support/` 或只留在源码包外
5. 从当前运行目录复制 `.env`；确认 `DETECTOR_WORKER_KEY` 至少 32 字节，且不同于 Admin/Intake Worker Key；`SESSION_SECRET_KEY` 与 `BOT_SECRET_ENCRYPTION_KEY` 各自独立且至少 32 字节（v3.7.92 起强制，缺省会话密钥等于公开可伪造登录态）；`API_DOCS_ENABLED=false`
6. 如果启用搜索引擎通知或站点验证：将 `INDEXNOW_KEY`、`BING_SITE_VERIFICATION`、`BAIDU_SITE_VERIFICATION` 写入生产 `.env`；`BING_WEBMASTER_API_KEY` 和 `BAIDU_PUSH_TOKEN` 只放在执行提交脚本的本机或 CI，不写入 Web 容器。未配置 `INDEXNOW_KEY` 时 `/indexnow-key.txt` 应保持不可用
7. `docker network create pricememo_frontend`（已存在则忽略报错）；确认 `/opt/ai-price-radar-v3/apps/web/public/data` 存在且属主为 `10001:10001`（importer 镜像以该非 root uid 写入公开快照）
8. python3 scripts/production_preflight.py —— 这是硬门禁：退出码非 0 必须中止部署，不得带病覆盖运行目录
9. docker compose ... config -q；确认 `source-detector` 没有数据库凭据、默认网络或 Docker socket
10. 覆盖 /opt/ai-price-radar-v3，但保留 `.env`、`data/`、`backups/`
11. 创建 `/opt/ai-price-radar-v3/data/support`，将两个二维码安装为 `wechat.jpg` 和 `alipay.jpg`，目录权限设为 `755`、文件权限设为 `644`

百度验证文件的 staging 安装示例（在远端 Linux staging 主机执行；文件名以百度后台当前下载的文件为准）：

```bash
# 将 STAMP 替换为本次部署记录中的时间戳。
STAGING="/opt/ai-price-radar-staging-STAMP"
BAIDU_FILE="baidu_verify_codeva-27l7NEdkV0.html"
install -D -m 0644 "/tmp/$BAIDU_FILE" "$STAGING/apps/web/public/$BAIDU_FILE"
test "$(stat -c '%s' "/tmp/$BAIDU_FILE")" = "$(stat -c '%s' "$STAGING/apps/web/public/$BAIDU_FILE")"
sha256sum "$STAGING/apps/web/public/$BAIDU_FILE"
```

该文件是生产部署材料，不属于 Git release；不要执行 `git add seo/`，也不要把它放进 `git archive`。如果百度后台生成了新的文件名或内容，先替换本机 `seo/` 下的文件，再同步修改本节和第 3 步中的文件名。
```

随后构建并依次切换 API、来源检测 Worker、Web：

```bash
cd /opt/ai-price-radar-v3
# collector-control 必须保留：缺少它重建 API 时会把 API 移出采集网关网络，Oracle 领取全部 502（2026-12-09 事故）。
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.pricememo.yml -f docker-compose.collector-control.yml"

$COMPOSE build api source-detector web
$COMPOSE build importer

# 本次改动邮件通知配置或 Worker 代码时，取消下一行注释后执行
# $COMPOSE build notification-worker

# 本次改动 crawler/ 或 Crawler Dockerfile 时必须执行
$COMPOSE build crawler

# Release Notes 要求迁移时，在切换 API 前用新 API 镜像执行；脚本名按版本替换。
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_productization_v5.py

# 店铺收录状态机与邮件 Outbox 迁移；重复执行安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_shop_intake_v6.py

# 报价历史币种迁移；在切换读取 offer_history.currency 的 API 前执行，重复执行安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_currency_v7.py

# 来源自动识别与收录状态约束迁移；会把 merchant_feed 规范为 merchant_json，
# 合并同 URL 冲突记录；在切换读取新字段的 API 前执行，重复执行安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_source_intake_v8.py

# 来源平台枚举迁移：允许 WooCommerce 与 Schema.org 独立站来源进入收录与发布流程；
# 在切换读取新平台字段的 API 前执行，重复执行安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_source_platforms_v9.py

# v10 统一来源发现表：创建 source_discovery_runs 与 source_candidates；
# 必须先在生产 API 切换前在临时 PostgreSQL 16 演练两次，重复执行安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_source_discovery_v10.py

# 16688 平台来源枚举迁移：允许 16688 店铺申请、发现候选和快照发布；
# 必须在 v10 之后、切换包含 16688 支持的 API / Worker / 发布器前执行，重复执行安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_source_platform_16688_v11.py

# 16688 库存状态订正 (v12)；把 16688 平台 offer 与 offer_history 中
# stock_status='unknown' 且原始抓取数据显示有货的记录订正为 in_stock，重复执行安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_16688_stock_status_v12.py

# 用户账号体系与机器人绑定表结构迁移 (v13)；创建 users, user_sessions, auth_codes, user_bot_bindings，重复执行安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_user_auth_and_bot_v13.py

# 用户价格订阅与通知表结构迁移 (v14)；创建 user_product_subscriptions，扩展 user_bot_bindings，重复执行安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_user_subscriptions_v14.py

# Claude 商品细分迁移 (v15)；确保 claude-pro-20x 与 claude-team 商品存在，
# 并把 claude-pro 下的团队/20x offer 重新分类，重复执行安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_claude_subdivision_v15.py

# 店铺优惠券与营销口令结构迁移 (v16)；创建 shop_coupons 与 coupon_campaigns，幂等安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_shop_coupons_v16.py

# 商品外链点击与访问统计表结构迁移 (v17)；offers 增加 click_count，创建 offer_clicks，幂等安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_offer_clicks_v17.py

# 优惠券活动关联迁移 (v18)；shop_coupons 增加 campaign_id 与相关索引，依赖 v16 已创建的表，幂等安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_shop_coupon_campaign_v18.py

# 优惠券店铺绑定迁移 (v19)；shop_coupons / coupon_campaigns 增加店铺绑定字段与索引，幂等安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_coupon_shop_binding_v19.py

# 用户密码字段迁移 (v20)；users 增加 password_hash 字段以支持密码登录，幂等安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_user_password_v20.py

# 中转站申请、凭据与探活样本迁移 (v22)；v3.9.15 / v3.9.16 切换前执行，
# 必须先在临时 PostgreSQL 16 演练两次，保留旧中转站且重复执行安全
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_relay_monitoring_v22.py

# 中转站连接耗时、首 Token 与缓存用量迁移 (v23)；v3.9.19 切换前执行，
# 必须在 v22 后先用临时 PostgreSQL 16 演练两次。旧记录新增指标保持 NULL，
# 不补造历史数据。shared_http 同步重建 source-detector、crawler 和 importer。
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_relay_probe_metrics_v23.py

# v24 中转站模型/分组目录、人工分组与持久图标缓存；先在临时 PostgreSQL 16 连续演练两次。
# 仅增加空缓存和空分组，不补造历史资料。shared_http 变更同步重建
# source-detector、crawler 和 importer。
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_relay_model_catalog_v24.py

# v25 糖果测试与重复输入缓存基准；v3.9.29 / v3.9.30 切换前，在临时 PostgreSQL 16
# 连续演练两次。新增字段保持 NULL，旧短提示不计入新缓存统计。
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_relay_benchmark_v25.py

# v33 中转站鹈鹕测智表与调度列迁移；v3.9.140 切换 API 前，在临时 PostgreSQL 16
# 连续演练两次。新增 `relay_stations.next_pelican_at` 与 `relay_pelican_results`，重复执行安全。
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_relay_pelican_v33.py

# v35 彩蛋成品号/福利迁移；v3.9.176 切换 API 前，在临时 PostgreSQL 16 连续演练两次。
# 将 `shop_coupons.code` 扩容为 TEXT 并新增 reward_type / usage_note / allow_lucky_drop 等列，重复执行安全。
docker run --rm \
  --network ai-price-radar_default \
  --env-file .env \
  -v "$PWD:/workspace:ro" \
  -w /workspace \
  ai-price-radar-api \
  python scripts/migrate_coupon_account_rewards_v35.py

$COMPOSE up -d --no-deps api
# 等待 ai-price-radar-api-1 healthy，确认 /health 返回目标版本
# 确认 API 仍在采集网关网络，且网关一分钟内没有新的 "no such host"：
docker inspect -f '{{json .NetworkSettings.Networks}}' ai-price-radar-api-1 | grep -q ai-price-radar_collector_gateway
docker logs --since 1m ai-price-radar-collector-gateway-1 2>&1 | grep -c 'no such host' # 应为 0

$COMPOSE up -d --no-deps source-detector
# 确认 Worker 仅连接 detector_control/detector_egress，日志无持续领取或回报错误

$COMPOSE up -d --no-deps web
# 若本次发布包含邮件通知配置或 Worker 代码，同时取消下一行注释并切换 notification-worker
# $COMPOSE up -d --no-deps notification-worker
# 确认公网首页的 `<meta name="application-version" content="目标版本">` 与 Tag 一致
```

API 失败时立即恢复旧 API 镜像；Web 失败时只恢复旧 Web 镜像。不要回滚或重建 PostgreSQL。

迁移必须先在临时数据库演练，并确认可重复执行。没有迁移要求的版本省略迁移命令，不能自行推断或新增数据库操作。

## 5. 固定验收

以下项目全部通过即视为部署完成：

```text
[ ] https://ai.pricememo.cn/health 返回 status=ok 和目标版本
[ ] API、Web、DB、source-detector 容器运行，API/DB 为 healthy
[ ] source-detector 不含 DATABASE_URL/Redis/Docker socket，且未加入默认数据库网络
[ ] OpenAPI 包含本版本新增字段
[ ] 新收录申请按 submitted → detecting → pending_review 流转；批准的 Dujiao/Merchant/WooCommerce/Schema.org/16688 来源只有 public_offer_count > 0 才为 published
[ ] `DISCOVERY_WORKER_KEY` 已配置且与 Admin/Intake/Detector Key 不同；crawler 的 `discover-sources` 与 source-detector 候选领取均已接线
[ ] 首次发现运行产生 source_discovery_runs 记录；合格候选经 claim/qualify/result 进入 source_intakes（origin=discovery）
[ ] Schema.org 候选默认停留在 pending_review，未被自动批准（除非显式开启 DISCOVERY_SCHEMA_AUTO_APPROVE）
[ ] 已 published 且仍启用的 Dujiao/Merchant/WooCommerce/Schema.org/16688 来源在连续两次完整刷新中都存在；disabled 来源在下一快照移除
[ ] 首页、报价目录和一个商品详情页可正常访问
[ ] 首页的 `application-version` 元信息与 Tag 版本一致（例如 Tag `v3.9.13` 对应 `content="3.9.13"`），与 API `/health` 版本相同
[ ] `https://ai.pricememo.cn/baidu_verify_codeva-27l7NEdkV0.html` 返回 200，响应体与百度提供的验证文件完全一致
[ ] 真实商品的可信最低价与 related_lowest_price 口径正确
[ ] API/Web 部署后日志无 traceback、exception、critical
[ ] 三个 systemd timer 已恢复为 active
[ ] 数据库备份、旧源码包和旧镜像回滚标签存在
[ ] 本次改动 crawler/ 时，新 Crawler 镜像已构建且旧镜像回滚标签存在
[ ] `ai-price-radar-importer` 已从当前 Tag 构建，且完整发布由该镜像执行
[ ] 本次改动 crawler/、pipeline/ 或数据库结构时，一次完整多来源发布结束，日志确认所有来源成功且 published=true
```

恢复定时器：

```bash
systemctl start \
  ai-price-radar-inventory.timer \
  ai-price-radar-refresh.timer \
  ai-price-radar-discover.timer
```

## 6. 可选加固与配套说明

- **systemd 降权**：三个 `ai-price-radar-*.service` 默认以 root 运行（脚本需要 `chown 10001` 和 docker CLI）。如需降权，先一次性配置：

  ```bash
  sudo useradd -r -s /usr/sbin/nologin pricememo
  sudo usermod -aG docker pricememo
  sudo chown -R pricememo:pricememo /opt/ai-price-radar-v3/data /opt/ai-price-radar-v3/apps/web/public/data
  ```

  然后在三个 service 中取消 `User=pricememo` / `Group=pricememo` 注释并 `systemctl daemon-reload`。降权后 `refresh_remote.sh` 会自动跳过 `chown`（仅 root 可执行），目录属主必须预先配置好。注意 docker 组成员实际上等同 root 权限，降权的意义在于 unit 内脚本逻辑不再直接以 root 身份运行。
- **备份保留期**：`scripts/backup_postgres.sh` 默认保留最近 14 份备份，可用 `BACKUP_KEEP_COUNT` 覆盖（0 为禁用清理）。
- **品牌与兼容性豁免**：项目已更名 "AI Price Memory"，但 Atom feed 的 `urn:ai-price-radar` ID、`/.well-known/price-radar.json`、localStorage 键前缀 `apr:`/`ai-price-radar:*` 等对外契约与用户数据键有意保留旧名，避免破坏外部 Agent 与已有浏览器数据；不要在收口文案时"顺手"改掉这些标识符。
- **完整门禁脚本**：第 1 节的手工检查也可以用 `scripts/validate_release.sh` 一次性执行（api/pipeline/detector/scripts 四个测试套件 + 版本一致性 + Web 构建，需本机 bash 环境）。

恢复后可能因 `Persistent=true` 立即补跑一次，这是正常调度。普通 API/Web 发布记录任务已启动即可，不要等待后续每个周期；涉及爬虫、数据管道或数据库结构的发布，才等待一次任务完成并确认 `failed=0`。

## 回滚

```bash
cd /opt/ai-price-radar-v3
COMPOSE="docker compose -f docker-compose.yml -f docker-compose.pricememo.yml -f docker-compose.collector-control.yml"

docker image tag ai-price-radar-api:rollback-STAMP ai-price-radar-api:latest
docker image tag ai-price-radar-web:rollback-STAMP ai-price-radar-web:latest
# 仅在部署前已保存 source-detector 回滚标签时执行下一行
docker image tag ai-price-radar-source-detector:rollback-STAMP ai-price-radar-source-detector:latest
$COMPOSE up -d --no-deps --force-recreate api source-detector web

# 本次发布改动 crawler/ 时同时恢复 Crawler 镜像
docker image tag ai-price-radar-crawler:rollback-STAMP ai-price-radar-crawler:latest
```

若发布同时修改了定时脚本、crawler 或 pipeline，再恢复 `backups/source_pre_deploy_STAMP.tar.gz` 中的源码。数据库仅在明确存在不兼容迁移且获得单独批准时恢复。

v3.7 回滚补充：应用回滚不删除 v10 表（`source_discovery_runs` / `source_candidates`），旧版本代码不读取新表，不应受影响；不回滚 PostgreSQL。发现系统异常时可单独暂停 `ai-price-radar-discover.timer` 或停止新 Discovery Worker，当前公开快照不会因发现系统失败而变化。
