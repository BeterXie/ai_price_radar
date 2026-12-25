<p align="center">
  <img src="apps/web/public/brand/logo-icon.png" width="96" height="96" alt="AI Price Memory Logo" />
</p>

<h1 align="center">AI Price Memory · 开源 AI 订阅比价与 API 中转站实测雷达</h1>

<p align="center">
  <strong>以可核验公开报价为基础，以官方订阅价为基准，以每小时实测探活检验中转站。</strong><br />
  聚合 <strong>1,055+</strong> 公开店铺、<strong>43,500+</strong> 条实时报价，覆盖 ChatGPT Plus / Pro / Business、Claude Pro / Max、Gemini Pro / Ultra、Grok、Cursor 等主流 AI 订阅与账号，并提供 <strong>35+ API 中转站</strong> 的可用率、Prompt Cache 缓存命中率与「鹈鹕测智」SVG 实测监控。
</p>

<p align="center">
  <a href="https://ai.pricememo.cn/">
    <img src="https://img.shields.io/badge/%E5%9C%A8%E7%BA%BF%E7%AB%99%E7%82%B9-ai.pricememo.cn-1f6f50?style=flat-square" alt="在线站点 ai.pricememo.cn" />
  </a>
  <a href="https://ai.pricememo.cn/relays">
    <img src="https://img.shields.io/badge/API%20%E4%B8%AD%E8%BD%AC%E7%AB%99-%E9%B9%88%E9%B9%95%E6%B5%8B%E6%99%BA-0f766e?style=flat-square" alt="API 中转站实测监控" />
  </a>
  <a href="https://ai.pricememo.cn/developers">
    <img src="https://img.shields.io/badge/Open%20API-Agent%20%2F%20MCP-2563eb?style=flat-square" alt="开放 API 与 MCP Server" />
  </a>
  <a href="https://qm.qq.com/q/zAbYAfRPji">
    <img src="https://img.shields.io/badge/QQ%20%E4%BA%A4%E6%B5%81%E7%BE%A4-%E7%82%B9%E5%87%BB%E5%8A%A0%E5%85%A5-1d9bf0?style=flat-square" alt="加入 AI Price Memory QQ 交流群" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/License-MIT-111827?style=flat-square" alt="MIT License" />
  </a>
  <a href="https://github.com/BeterXie/ai_price_radar/stargazers">
    <img src="https://img.shields.io/github/stars/BeterXie/ai_price_radar?style=flat-square&color=f59e0b" alt="GitHub Stars" />
  </a>
</p>

<p align="center">
  <strong>简体中文</strong> ·
  <a href="./README_EN.md">English</a>
</p>

<p align="center">
  <a href="https://ai.pricememo.cn/">在线站点</a> ·
  <a href="#核心模块">核心模块</a> ·
  <a href="#适合谁">适合谁</a> ·
  <a href="#解决什么痛点">解决痛点</a> ·
  <a href="#api-中转站监测与鹈鹕测智">中转站测智</a> ·
  <a href="#公开-apiagent-快照与-mcp-server">开放 API / MCP</a> ·
  <a href="#不做什么与中立边界">中立边界</a> ·
  <a href="#架构与快速开始">快速开始</a> ·
  <a href="#faq">FAQ</a> ·
  <a href="#公开文档">文档</a>
</p>

---

> [!NOTE]
> **中立声明**：本项目不是 OpenAI、Anthropic、Google、xAI、Cursor 或任何第三方店铺的官方网站；仅整理无需登录即可访问的公开报价与实测数据，**不参与交易、不代收款、不提供担保**。每条报价均保留原站链接与观测时间，下单前请务必回到来源页面再次核对价格、库存与售后条件。

<p align="center">
  <img src="docs/screenshots/01-homepage.png" alt="AI Price Memory 首页价格走势与实时报价目录" width="100%" />
</p>

## 核心模块

AI Price Memory 围绕「**买前比价、用前验质、程序可接**」提供一整套公开决策入口：

| 模块 | 解决的问题 | 线上入口 |
| --- | --- | --- |
| **AI 订阅报价目录** | 聚合 1,055+ 公开店铺、72 个标准产品目录与 43,500+ 条报价，按品牌、官方档位、来源平台、交付方式（直充 / 成品号 / 卡密）、周期、质保与有货状态多维筛选 | [报价目录](https://ai.pricememo.cn/products) |
| **API 中转站与鹈鹕测智** | 每小时对 35+ 中转站进行真实模型探活，公开响应耗时、站点 PING、7 天可用率、首字延迟 P50、**24h 重复输入缓存命中率（Prompt Cache）** 与「鹈鹕骑自行车」SVG 2D 动画实测 | [中转站监控](https://ai.pricememo.cn/relays) |
| **降价榜 & Team 车提醒** | 追踪最近一轮实时降价排行与波动幅度，自动汇总可上车 Team 席位并过滤已结束车次 | [降价榜](https://ai.pricememo.cn/alerts?view=drops) · [Team 车](https://ai.pricememo.cn/alerts?view=team) |
| **价格周报 & 实用工具** | 每周 AI 订阅与中转站行情复盘；内置 AI 工具导航、在线 2FA 验证器、订阅 vs API 成本计算器、主流模型档位对比与 Skills 技能库 | [价格周报](https://ai.pricememo.cn/reports) · [AI 工具](https://ai.pricememo.cn/tools) · [模型对比](https://ai.pricememo.cn/compare) |
| **开放 API / Agent / MCP** | 免鉴权只读 REST API、无账号 Atom 价格监控订阅、`/.well-known/price-radar.json` 不可变静态快照流，以及可本地运行的只读 MCP Server | [开发者文档](https://ai.pricememo.cn/developers) · [MCP Server](./packages/mcp-server/README.md) |
| **自助收录与公开纠错** | 支持商家提交链动小铺、Dujiao-Next、独立站或通用 JSON Feed；支持用户提交价格/库存纠错与商家公开回应 | [申请收录](https://ai.pricememo.cn/shops/submit) · [报价方法](https://ai.pricememo.cn/methodology) |

---

## 适合谁

- **正在选购 ChatGPT Plus / Pro / Business、Claude Pro / Max、Gemini Pro / Ultra、Grok、Cursor 等订阅的个人用户**：快速对比官网参考价与多渠道实时有货报价，看清直充、成品号、半成品号与号池的差异。
- **需要接入第三方 API 中转站的开发者与团队**：不再盲信宣传倍率，直接对照 7 天可用率、首字延迟 P50、24h Prompt Cache 真实命中率与近 7 天「鹈鹕测智」实测输出。
- **关注历史行情与价格异动的理性买家**：通过 7/30/90 天历史价格走势、降价榜、本地/云端关注清单和 Atom 订阅，避免在高位接盘或被低价引流误导。
- **想接入实时价格数据的 AI Agent 与开源开发者**：直接消费不可变静态 JSON 快照、REST API 或内置 MCP Server，也可基于 MIT 协议用 Docker Compose 完整自托管。

---

## 解决什么痛点

1. **渠道分散、手动比价耗时**：报价散落在链动小铺、云猫寄售、16688、卡密小店、Dujiao-Next 和各类独立站点，人工逐一翻查效率极低。
2. **交付形态混杂、低价引流严重**：把“1 天体验号”“押金租号”“共享号池”和“月付直充/独享成品号”混在一起算最低价，会让比价彻底失真。
3. **过期/缺货报价干扰判断**：很多站点挂着极低历史价但早已无货，或长期无人维护。
4. **中转站“降智、套壳、假缓存”难分辨**：仅看标称折扣和单次连通性，看不出上游是否偷换小模型或丢弃 Prompt Cache。
5. **缺少可复用的开放数据接口**：绝大多数比价站只能网页人肉翻看，无法接入自动化脚本、RSS/Atom 或 Claude / Cursor 等 AI Agent 工作流。

---

## AI Price Memory 如何解决

<p align="center">
  <img src="docs/screenshots/02-product-compare.png" alt="AI Price Memory ChatGPT Plus 多渠道同款聚合与筛选比价" width="100%" />
</p>

- **标准产品与交付形态解耦**：统一归类品牌与官方套餐层级，再独立识别交付形态（标准订阅、官方直充、成品号、半成品号、号池、中转、验证服务等）；**主最低价只取可直接比较且已确认有货的正常 CNY 报价**，异常低价（低于 ¥1 或不到同交付方式中位价 40%）自动标注提示，不污染主行情。
- **同款指纹聚合与 90 天趋势**：按标题、描述摘要、交付形态、周期与质保生成同款指纹，默认合并跨店铺重复条目；按天聚合 90 天可比最低价、常见中位价与有货数量。
- **纯客观店铺信号（不合成主观黑盒分）**：公开展示店铺已收录天数、报价存活中位数、近 30 天上新/下架与调价频次、异常低价占比、自动发货与质保分布、公开纠错次数，每项均附样本量。
- **完整原子快照发布**：多来源采集（Playwright / API / Merchant JSON Feed）经 SQLite 校验后原子切换发布至 PostgreSQL，任一来源短暂失败时保留上一份可用目录，不出现半截脏数据。

---

## API 中转站监测与「鹈鹕测智」

<p align="center">
  <img src="docs/screenshots/03-relay-pelican-monitor.png" alt="AI Price Memory API 中转站健康监测与鹈鹕测智 SVG 实测" width="100%" />
</p>

在 [中转站监控专区](https://ai.pricememo.cn/relays)，系统每小时自动对已接入探活的中转站执行真实请求采样：

- **基础可用与延迟**：实时记录响应总耗时、站点 PING、近 60 次探测健康绿条、7 天可用率与 24 小时首字延迟（TTFT P50）。
- **24 小时重复输入缓存命中率（Prompt Cache）**：持续校验中转站是否真正透传上游缓存，剔除极值后统计有效均值与采样次数，帮助识别“假缓存 / 重复计费”。
- **「鹈鹕测智」SVG 2D 动画实测**：借鉴社区经典的 Pelican on a bicycle 视觉编码评测思路，每小时让各中转站当前探测模型实时绘制「鹈鹕骑自行车」SVG 2D 动画，保留近 7 天画作与生成耗时，点击缩略图即可在隔离沙箱内全屏检查作画细节，直观分辨模型能力是否出现明显降智。

> 赞助展示与客观监测数据严格分离：带「赞助」标识的卡片会明确披露合作关系，但探活成功率、延迟、缓存命中率与鹈鹕画作均来自同一套自动化探测流水线。

---

## 公开 API、Agent 快照与 MCP Server

所有公开只读接口与网页目录共享同一份已发布快照，无需注册即可访问（请合理控制频率并启用缓存）：

### 1. 公开 REST API 与免登录 Atom 订阅

```text
GET  https://ai.pricememo.cn/api/v1/products                         # 标准产品列表与行情概况
GET  https://ai.pricememo.cn/api/v1/products/{slug}                  # 单个产品详情与可比统计
GET  https://ai.pricememo.cn/api/v1/products/{slug}/groups?limit=30  # 同款聚合报价组（分页）
GET  https://ai.pricememo.cn/api/v1/products/{slug}/history?days=90  # 90 天历史价格与库存趋势
GET  https://ai.pricememo.cn/api/v1/relays                           # 中转站健康、缓存率与探活指标
GET  https://ai.pricememo.cn/api/v1/corrections                      # 已解决公开纠错摘要
GET  https://ai.pricememo.cn/api/v1/watch.atom?targets=chatgpt-plus:100,claude-pro
```

### 2. AI Agent 不可变静态快照协议

面向自动化脚本与大模型 Agent，零数据库压力、可永久缓存：

- `GET https://ai.pricememo.cn/.well-known/price-radar.json` — RFC 风格自发现元数据指针
- `GET https://ai.pricememo.cn/price-radar-api.md` — 面向 LLM / Agent 的 Markdown 接入说明
- `GET https://ai.pricememo.cn/data/latest.json` — 最新快照指针（约 1KB，建议轮询间隔 ≥ 60s）
- `GET https://ai.pricememo.cn/data/v1/snapshots/{id}.json` — 不可变静态快照文件

### 3. 内置只读 MCP Server（Claude Desktop / Cursor / Codex）

本仓库在 [`packages/mcp-server`](./packages/mcp-server) 内置了零凭证、零第三方重依赖的只读 MCP Server（支持 Node.js ≥ 18，基于标准 stdio JSON-RPC），开箱提供 5 个工具：`list_ai_products`、`get_product_quotes`、`get_product_price_history`、`list_relay_stations`、`get_latest_snapshot`。

在 Claude Desktop / Cursor / Windsurf 的 MCP 配置中添加：

```json
{
  "mcpServers": {
    "ai-price-memory": {
      "command": "node",
      "args": ["/path/to/ai_price_radar/packages/mcp-server/src/index.mjs"]
    }
  }
}
```

完整工具参数与测试方式见 [`packages/mcp-server/README.md`](./packages/mcp-server/README.md)。

#### 在 Glama 上在线试用（MCP Inspector）

[![AI Price Memory MCP server – quality and maintenance score on Glama](https://glama.ai/mcp/servers/BeterXie/ai_price_radar/badges/card.svg)](https://glama.ai/mcp/servers/BeterXie/ai_price_radar)

安装前也可以直接在 [Glama MCP Server 页面](https://glama.ai/mcp/servers/BeterXie/ai_price_radar) 中：

- 浏览本 MCP Server 的工具定义与质量评分
- 使用 [Glama MCP Inspector](https://glama.ai/mcp/inspector) 在线测试工具调用

---

## 不做什么与中立边界

- **不做交易闭环**：不卖号、不代充、不收款、不担保售后，也不存储任何卡密、账号密码、用户订单或支付信息。
- **不把商业合作混入客观统计**：广告与赞助栏位一律带明显「广告 / 赞助」标识，并可在后台全局一键开关；赞助关系不改变标准产品最低价计算、风险提示与中转站实测探活结果。
- **不绕过反爬验证**：浏览器采集保持请求间隔并内置熔断保护，不自动绕过 CAPTCHA 或 WAF；仅采集公开可见页面或商家主动提交的公开 JSON Feed。

---

## 架构与快速开始

```mermaid
flowchart LR
    A["公开店铺 / 商家 JSON Feed"] --> B["Playwright & Connector 采集"]
    B --> C["SQLite 校验与规则/LLM 分类"]
    C --> D["原子快照幂等同步"]
    D --> E["PostgreSQL 16"]
    E --> F["FastAPI 公开与管理 API"]
    F --> G["Next.js 15 网页目录"]
    F --> H["静态快照 / Atom / MCP Server"]
```

| 层 | 技术栈 |
| --- | --- |
| **Web 前端** | Next.js 15、React 19、Tailwind CSS 4 |
| **后端 API** | FastAPI、SQLAlchemy 2、Pydantic |
| **存储与管道** | PostgreSQL 16、SQLite、Python、psycopg |
| **采集与探活** | Python、Playwright Chromium、异步中转站探活与 SVG 评测 |
| **Agent / MCP** | Node.js ESM MCP Server、RFC `.well-known` 静态快照 |
| **部署运维** | Docker Compose、Caddy、systemd |

### Docker Compose 一键启动

```bash
git clone https://github.com/BeterXie/ai_price_radar.git
cd ai_price_radar
cp .env.example .env
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build -d
```

Windows 环境复制 `.env.example` 为 `.env` 后可直接运行 `start_windows.bat`。

启动后默认入口：

- 网站首页：`http://localhost:3000`
- 管理后台：`http://localhost:3000/admin`
- API 文档：`http://localhost:8000/docs`
- 健康检查：`http://localhost:8000/health`

> 项目默认不写入演示数据；如需本地体验，可在 `.env` 中临时设置 `SEED_DEMO_DATA=true`。完整环境变量、生产迁移脚本与采集调度见 [部署指南](docs/DEPLOYMENT.md) 与 [生产快速部署](docs/QUICK_DEPLOY.md)。

### 开发与测试

```bash
make test-api          # 运行 FastAPI / 分类器 pytest 用例
make build-web         # 前端类型检查与 Next.js 生产构建
npm --prefix packages/mcp-server test   # 运行只读 MCP Server 端到端测试
```

---

## FAQ

<details>
<summary><strong>AI Price Memory 是卖 AI 账号或中转额度的商家吗？</strong></summary>

不是。本站仅聚合公开可访问的商品报价与中转站实测指标，不参与交易、收款、发货与售后。购买前请务必跳转原站核对最新价格、库存与售后条款。
</details>

<details>
<summary><strong>为什么同一个 ChatGPT Plus 既有十几块也有上百块？</strong></summary>

因为不同店铺交付形态完全不同（例如 1 天体验号、共享号池、半成品首登号、独立月付成品号、官方账号代充）。本站会将交付形态拆开，并仅用同口径可直接比较的正常有货报价计算主最低价，对明显偏离中位价的异常低价标注风险提示。
</details>

<details>
<summary><strong>商家或中转站站长如何申请收录？</strong></summary>

直接访问 [申请收录页面](https://ai.pricememo.cn/shops/submit) 提交店铺首页、商品页或公开 HTTPS JSON Feed。系统会自动识别来源平台类型并进入审核与来源验证流程，验证通过并进入完整公开快照后上线。Connector 规范见 [docs/CONNECTORS.md](docs/CONNECTORS.md)。
</details>

<details>
<summary><strong>为什么采用 MIT 协议而不是限制商用的源码开放协议？</strong></summary>

我们希望比价规则、分类口径、异常低价识别和中转站探活方法尽可能透明且可复用。代码按 [MIT License](LICENSE) 完整开源；同时第三方品牌、商标与来源站商品数据仍归各自权利人所有。
</details>

---

## 公开文档

- [系统架构说明](docs/ARCHITECTURE.md)
- [报价整理方法（在线版）](https://ai.pricememo.cn/methodology)
- [数据采集与合规政策](docs/DATA_POLICY.md)
- [账号套餐与中转站监测说明](docs/ACCOUNT_PLANS_AND_RELAY_MONITORING.md) · [中转站监控设计](docs/RELAY_MONITORING.md)
- [辅助商品目录说明](docs/AUXILIARY_CATALOG.md)
- [数据源 Connector 与商家 JSON Feed 规范](docs/CONNECTORS.md)
- [部署指南](docs/DEPLOYMENT.md) · [生产快速部署](docs/QUICK_DEPLOY.md) · [项目交接文档](docs/HANDOVER.md)
- [贡献指南](CONTRIBUTING.md) · [安全报告说明](SECURITY.md)

---

## Star 趋势

<a href="https://www.star-history.com/#BeterXie/ai_price_radar&Date">
  <img src="https://api.star-history.com/svg?repos=BeterXie/ai_price_radar&type=Date" alt="AI Price Memory Star History Chart" width="100%" />
</a>

## 参与贡献

欢迎通过 Issue、Discussion 或 Pull Request 参与改进：

- 新增公开数据源 Connector 或解析规则修复
- 改进商品分类、交付形态识别与异常低价规则
- 完善 MCP Server 工具集、前端交互与文档

提交前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，不要提交真实凭据、数据库文件或私有会话状态。安全漏洞请勿在公开 Issue 披露，详见 [SECURITY.md](SECURITY.md)。

## 开源协议与免责声明

代码采用 [MIT License](LICENSE) 开源。第三方品牌、商标、商品信息与中转站内容仍归各自权利人所有。本项目及其在线实例仅用于整理公开报价与技术研究，不对第三方商品真实性、账号安全、交易结果或售后服务作出保证；部署与采集行为请自行遵守目标站点条款与当地法规。
