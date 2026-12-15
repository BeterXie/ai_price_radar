# 独立采集节点

## 广州节点

- 公开网站、API、PostgreSQL、任务分配、卡密小店、验收和发布在主站。广州仅接收网页采集所需的来源清单及四种专用 Worker 凭据，后者分别以只读文件挂载。不要复制主站环境文件、云账号凭据、用户库或登录会话。
- 主站 `data/collector-ssh/peer.env` 指定 `COLLECTOR_HOST` 与绝对路径 `COLLECTOR_SSH_DIR`。目录仅供 root 使用，其中的 `id_ed25519` 仅用于该节点，`known_hosts` 固定经独立通道核实的主机公钥。远端隧道账号只允许来自主站的远程转发，限监听采集网桥的 18081，禁止交互登录。主站入站网关仍只绑定本机 18083。
- 广州 `config/release.env` 必须填写本机公网 `COLLECTOR_NODE_IPV4`、已验证的 `COLLECTOR_RELEASE`、独立的 `COLLECTOR_WORKER_ID` 和 `COLLECTOR_LDXP_WORKER_ID`。按下方网桥及防火墙步骤准备后，首次迁移先启动 collector 和 detector。
- 每小时刷新时设置 `COLLECTOR_HTTP_WORKERS=3`、`COLLECTOR_16688_CACHE=false`、`COLLECTOR_16688_CACHE_SECONDS=0`。16688 直连保持单线程、共享限速和冷却，其他两个线程采集独立站。每轮查询店铺和商品，只有已核验商户的分类名称在进程内缓存 3 至 6 小时，遇到新分类立即重新查询。重启后首轮需要重新加载分类。
- 浏览器验收通过后在两端打开 `COLLECTOR_LDXP_ENABLED=true`，广州使用完整 compose.yml，设置 `COLLECTOR_LDXP_INVENTORY_LIMIT=0`、`COLLECTOR_LDXP_EXTRA_SCAN=10`，每轮扫描所有命中店铺并补扫 10 个候选。保留 2 秒请求间隔和异常熔断，单店上限 120 秒。主站安装仓库的 collector-scan 和 collector-inventory 定时器，北京时间整点和半点分别入队，发布器每分钟处理完成结果。跨小时的批次完成后立即补一轮，同一通道不会并发。来源发现仍每天两次，卡密小店的商品列表仍由主站同步。
- 首个 HTTP 批次验证入库和公开文件后，再决定是否切换浏览器采集。浏览器未完成真实店铺试采前，保留主站的 LDXP 调度。通过后使用一致的 SQLite 副本，按独立通道步骤启用库存任务。任何时刻只允许一处负责同一通道。回滚时先停止远端采集与隧道，再还原原始检测范围、本地采集与定时器，主站继续持有唯一发布权。

主站 `.env` 中的 `COLLECTOR_RELEASE` 指定领取任务的 Oracle Worker 版本，留空时沿用主站 `VERSION`。主站单独升级时保留已验证的 Worker 版本。升级采集节点时，在当前批次发布结束后同步两端的版本设置。

主站保存审核结果、任务队列、商品库、快照与通知。甲骨文只运行来源验证、发现、浏览器扫描和公开商品采集，不持有 DATABASE_URL、Admin Key、机器人密钥或用户数据。

独立的 `ldxp-shop-sync` 商户自动对接服务继续留在主站，商户账号与写入权限不迁入采集节点。它通过商户 API 取得实际商品与价格；现有 Radar Bridge 的市场参考价方法未被调用，扫描库仅用于补充固定核心搜索词，不参与实际调价。旧 SQLite 保留作为回滚状态，不能再把它当成实时采集库。

## 运行边界

- 主站定时器创建持久采集批次；Worker 主动领取，租约每 30 秒续期。断线不占用主站 HTTP 请求；过期租约可以重领，旧租约的回报被拒绝。
- 同时只允许一个目录批次进入采集/发布，防止旧的全量结果覆盖新库存。发现任务与目录批次分开，按队列调度，不新增 Redis/RabbitMQ。
- 甲骨文按来源保存已完成结果，重启后续跑；保留真实采集时间。结果分来源标记成功、暂时失败或明确下架；不将失败当作空商品列表。
- 采集结果经压缩上传到主站私有目录；主站限制压缩、解压和单条记录大小，核对任务身份、来源顺序、记录完整性与租约。目录发布重新检查审批与店铺可见性，沿用唯一发布器。
- PostgreSQL 中的任务记录可追踪等待、运行、已采集、发布中、已发布和失败；已发布批次不重复入库或推送。

## 网络与凭据

- 主站通过固定主机密钥验证的 SSH 专用连接，把仅供 Worker 使用的网关反向转发到甲骨文 Docker 网桥。SSH 专用账号禁止交互、SFTP、任意命令及其他端口转发；只允许指定监听地址和端口。
- Worker 网关只代理已有发现/验证/收录与新增采集任务接口，拒绝后台、登录、数据库及任意其他路径。公网 Caddy 保持拒绝 internal 路由。
- Worker 使用独立随机密钥；发现、验证、目录采集分别鉴权。密钥只读挂载，日志禁止记录密钥和浏览器会话。
- 采集 Docker 网段通过原子更新的 DOCKER-USER/INPUT 规则拒绝访问宿主机、RFC1918、link-local、IPv6 与云元数据；仅放行指定 Worker 网关。容器自己的 loopback 与宿主机隔离，不承载任何应用服务；浏览器访问域名沿用 LDXP 白名单。无 Docker socket、无宿主 PID、cap_drop ALL、no-new-privileges，运行非 root。
- PinnedHTTPSClient 继续验证公网 DNS/IP、TLS 和响应预算。16688 的各进程共用限速状态。默认直连；按运营者授权启用下述专用订阅出口后，520/连接失败可有限换节点，403/429 仍触发冷却。所有出口都保留证书校验。
- 公网出口仅允许 DNS 与 HTTP/HTTPS；同时拒绝主站、甲骨文公网 IP 的回连，防止云平台公网 NAT 绕过宿主机规则。启动时核对 Docker 网络名、桥接口、子网及 IPv6 状态，并把专用跳转原子移到父链首位；改 IP 时同步更新 `collector_firewall.py` 中的宿主地址。

## 切换门禁

1. 代码评审、测试、CI、干净 Tag 与 docs/QUICK_DEPLOY.md 发布流程全部完成。
2. 甲骨文先建独立目录与镜像，现有 Caddy/API 转发服务不改动。
   主站构建时加入 `-f docker-compose.collector-control.yml build collector-gateway`。v3.9.94 起使用移除文件能力标记的专用 Caddy 镜像，保持非 root、cap_drop ALL 和 no-new-privileges，不能直接用带 file capability 的官方二进制替代。v3.9.95 起网关使用专用 `ai-price-radar_collector_gateway` 桥，仅 API 加入该网络；不要把网关加入默认数据库网络或 Docker internal 网络。
3. 暂停主站旧扫描调度、等待当前刷新完成，再一致性备份 SQLite 和浏览器会话；保留原文件作为回滚点。
   主站结果目录预建为 root:10001、02770；甲骨文预建 `pricememo_collection` 外部网桥（`br-pm-collect`，172.30.93.0/24，网关 .1），先安装隔离规则再启动 Worker。
   停止旧审批入口使用后，将一致的 SQLite 副本与 merchant_sources.json 放到 root 所有的私有迁移目录，仅这两个文件只读挂载给新 importer，运行 `python collector_jobs.py import-approvals --crawler-db /legacy/approvals.db --merchant-sources /legacy/merchant_sources.json`（无 merchant 配置时省略该参数）。它只导入已经批准且主库不存在的来源，保留现有禁用决定和隐藏店铺，重复运行不重复创建。切换后审批统一在主站后台维护；旧 `review-dujiao` 与 merchant_sources.json 不再作为新采集流程的审批入口，仅用于旧调度回滚。日常调度不再读取或挂载旧采集库与浏览器会话。
   安装 `pricememo-collector-firewall.service` 和 `pricememo-collector.service`；Compose 禁用 Docker 自动重启，由 systemd 管理整个采集服务，每次启动重新检查防火墙，规则失败时禁止启动。不得直接设置 `restart: unless-stopped` 绕过这个顺序。
4. 分阶段迁移时，将 `COLLECTOR_LDXP_ENABLED=false` 写入主站环境：主站继续运行 `refresh_remote.sh ldxp-only`，只扫描和发布 LDXP；Oracle `collector-scan.timer` 只领取已批准的非 LDXP 来源。验证 16688、HTTP 来源、发现/验证回传、任务续租、断线恢复、未授权请求拒绝、SSRF/云元数据拒绝。LDXP 验证挑战完成后，才切换该开关并迁移浏览器扫描。
5. 分阶段切换时，先验收 Oracle 首轮非 LDXP 采集发布成功，随后恢复主站 inventory/refresh timer（refresh 使用 `ldxp-only` 扫描100家），主站 discover 仅运行 `ldxp-discover`。启用 `collector-scan.timer`、`collector-discover.timer` 和 `collector-publish.timer`。Oracle 环境设置 `COLLECTOR_LDXP_ENABLED=false`，不触碰 LDXP 浏览器。发布器只保留最近主站 LDXP 报价，并且仅允许跨越独立的 LDXP 快照重新发布 HTTP 来源，其他并发修改仍拒绝。
   v3.9.103 起必须同时迁移 16688 收录安全检测：主站 `.env` 配置 `DETECTOR_16688_ON_ORACLE=true`、`DETECTOR_SCOPE=other`，Oracle detector 使用 `DETECTOR_SCOPE=16688`。领取 API 按官方 URL 的真实域名划分申请和发现候选，不信任申请者填写的平台。旧主站 Worker 即使省略 scope 也不能领取 16688；商品采集、申请验证是两个进程，必须均验收。
   切换时先停止旧主站 detector，升级 API 并应用分流配置，再启动两地 detector。删除 Oracle 旧 `partial.conf` 中只启动 `collector` 的覆盖，使用 `up --no-build --abort-on-container-exit collector detector`，仍由防火墙依赖约束启动。主站 LDXP 扫描继续运行。检查 Oracle 日志显示目标 intake ID 验证成功、批准后有公开商品才转为 published；先前 validation_failed 的申请需经后台重新排队，不会仅因服务迁移自动变更审核结论。
   来源入队统一将域名转为 IDNA ASCII。切换前检查历史待检测 URL，若 Unicode/全角域名正规化后是官方 16688，仅更新该记录的 source_url/canonical_url 为正规 URL（保留候选主键与审核状态）；在新的过滤规则启用前完成，防止旧文本绕过分流。
6. 回滚时停甲骨文 Worker、回收租约并恢复旧调度；保留任务与结果，数据库和既有快照不回滚。

## 16688 订阅出口与刷新间隔

使用 `collector/compose.proxy.yml` 可选叠加文件；只对官方两个 16688 域名启用，
不得设置全局 HTTP_PROXY/HTTPS_PROXY。主站 Worker 网关、其他来源、数据库和平台 API Key 不经过代理。
这是兼容现有采集协议的独立节点升级：按前文从 CI 成功的干净 Tag 构建两个 Worker，
保持主站 API/Web/importer 版本不变，只在当前批次结束后协调主站 `COLLECTOR_RELEASE`。
以后将这些 shared_http 变更部署到主站应用时，仍须按 QUICK_DEPLOY.md 重建对应服务。

1. 订阅地址写入 Oracle `secrets/16688-subscription.url`，root 所有、0600，禁止进入 Git、命令行参数或日志。
   运行 `python3 scripts/configure_collector_proxy.py --subscription-file /opt/pricememo-collector/secrets/16688-subscription.url`。
   它只把订阅当作节点 provider，不采用订阅中的端口、路由或控制器配置。私有配置与随机访问密钥由脚本产生。
2. 固定使用 `metacubex/mihomo:v1.19.34`。只读根文件系统、非 root、无 capabilities、无宿主端口映射。
   Worker 只访问 `172.30.93.10:7891` 的认证 CONNECT/固定组选点网关。
   Mihomo 的代理和控制器分别监听该容器网络命名空间的 `127.0.0.1:7890/9090`；
   网关与其共享网络命名空间，完整管理令牌只挂载给网关，Worker 只拿有限网关凭据。
   provider 每 24 小时更新；日志静默，避免第三方下载错误回显订阅地址。凭据文件不随备份公开分发。
3. 防火墙服务与采集服务的 ExecStartPre 均添加 `collector_firewall.py --enable-16688-proxy`。
   只允许访问网关端口及其已建立连接回包；只有代理容器可连接公共节点的非标准 TCP 端口，
   在此放行之前仍拒绝私网、云元数据、宿主机和主站地址。代理容器也不能访问 Worker 专用 18081 网关。
   其他 Worker 的出站端口限制保持有效。
   systemd 的 ExecStart/ExecStop 使用 `-f compose.yml -f compose.proxy.yml`，保持防火墙依赖和 systemd 重启管理。
4. 真实源请求先在 Worker 验证 DNS 公网地址，再 CONNECT 到固定数字 IP，TLS 仍校验原始域名。
   认证网关再次核对固定 IP 属于官方域名的公网 DNS 地址集合，Mihomo 再用 TLS SNI 限制域名，
   `override-destination=false` 保留原始固定 IP。其他目标默认 REJECT，不对公网提供管理面板。
5. 同一个请求最多访问 3 个节点；失败节点隔离 30 分钟，选点后通过正常官方 API 请求核验可用性。
   取消额外的 provider 站点探测，避免绕开限速和状态处理。520 或 CONNECT 失败才换节点；403/429、候选耗尽进入 15 分钟共享冷却。
   TLS 证书错误直接失败，不通过切换节点掩盖。扫描和检测共用锁，实际业务请求间隔至少 5 秒。
6. Oracle collector 对每家成功采集的 16688 店铺保存 6 小时完整缓存；其他平台不缓存。
   每小时仍可发布其他平台数据，但 16688 在到期前沿用原始 `observed_at`，不能伪造更新时间。
   新店铺没有缓存，会立即采集；失败与不完整结果不进入缓存。缓存单文件原子替换，
   过期文件定期清理且全局上限 512 MiB；缓存写入故障不丢弃已经成功采集的来源。
7. 切换前验证配置、认证拒绝、内网/元数据/跨来源拒绝，以及多个真实店铺 API。
   自动换节点用受控 520 测试验证，不制造上游故障。保留旧配置、systemd drop-in 与 Worker 镜像，
   回滚时恢复原配置、主站版本 pin 和无代理防火墙，再启动原服务。

## LDXP 独立通道与多代理并行刷新（v3.9.134+）

- Oracle `collector/compose.yml` 拆出 `collector-ldxp`（`COLLECTOR_LANES=ldxp`）与 `collector`（`COLLECTOR_LANES=catalog,discovery`），共享 `/data` 与 `/rates`（SQLite 启用 WAL）。非 LDXP 的 16688/HTTP 扫描不再阻塞 LDXP 库存刷新；卡密小店（`kmdian`）仍在主站发布阶段调用官方 API，密钥不进入 Oracle。
- 主站启用 `COLLECTOR_LDXP_ENABLED=true` 并安装 `ai-price-radar-collector-inventory.timer`（每小时半点幂等入队 `ldxp` 通道），同时停用主站旧 `ai-price-radar-inventory.timer`、`ai-price-radar-refresh.timer` 与 `ai-price-radar-discover.timer`。
- 启用多代理并行刷新时，在 Oracle 写入 `secrets/ldxp-proxies.txt`（root:10001、0640，每行一个已加白 Oracle 出口 IP 的公网 `ip:port`），在防火墙 `ExecStart` / `ExecStartPre` 追加 `--ldxp-proxy-file /opt/pricememo-collector/secrets/ldxp-proxies.txt`，并在 Compose 命令中叠加 `-f compose.ldxp-lanes.yml`。每个代理通道复用固定 `slot-N` 浏览器目录，单通道代理失败最多切换 3 次备用代理后自动降级为直连完成，站点 429 触发全通道立即停机。

## 16688 代理池并发刷新（v3.9.136+）

- 当使用已加白 Oracle 出口 IP 的公网 IPv4 HTTP 代理池时，将代理列表写入 Oracle `secrets/16688-proxies.txt`（root:10001、0640，每行一个 `ip:port`），在防火墙 `ExecStart` / `ExecStartPre` 使用 `--http-proxy-file /opt/pricememo-collector/secrets/16688-proxies.txt`（私有网段与宿主地址拦截仍在前面生效），并在 Compose 中叠加 `-f compose.16688-pool.yml`。
- `COLLECTOR_16688_PROXY_POOL_FILE` 仅对官方 16688 域名生效，保持固定数字 IP `CONNECT` 与完整 TLS 证书校验，不发送凭据头；按代理 IP 独立限速（默认 1.0 秒），代理连接失败或 520 仅隔离该代理 30 分钟并切备用代理，403/429 立刻触发全进程共享 15 分钟冷却。配合 `COLLECTOR_HTTP_WORKERS=10`、`COLLECTOR_16688_CACHE=false` 与 30 分钟 `ai-price-radar-collector-scan.timer`，全部 ~564 家 16688 与其余 HTTP 来源约 5 分钟完成一轮实时刷新。

## 主站本机 HTTP 采集回切（v3.9.142+）

- 当独立甲骨文采集节点不可用或希望全部非 LDXP 采集回到主站运行时，可在主站 Compose 命令中追加 `-f docker-compose.collector-local.yml` 启动轻量纯 Python `collector-http` 容器（`collector/Dockerfile.http`，不安装 Playwright，不连接数据库默认网络，仅连接 `detector_control` 与受 `ai-price-radar-detector-egress` 保护的 `detector_egress`）。
- 预建 `/opt/ai-price-radar-v3/data/collector-http` 与 `/opt/ai-price-radar-v3/data/collector-rates`（属主 `10002:10002`、权限 `0700`），使 `source-detector` 与 `collector-http` 共享 `/rates`（`COLLECTOR_RATE_DIR=/rates`）执行统一 16688 限速与 15 分钟 403/429 冷却。
- 主站 `.env` 设置 `DETECTOR_16688_ON_ORACLE=false`、`DETECTOR_SCOPE=all`，清空 `COLLECTOR_RELEASE`（跟随仓库 `VERSION`），保持 `COLLECTOR_ENABLED=true`、`COLLECTOR_LDXP_ENABLED=false`，停用 `ai-price-radar-collector-tunnel.service`；既有的 `collector-scan.timer`、`collector-discover.timer`、`collector-publish.timer` 与主站 LDXP 刷新定时器继续无缝工作。
