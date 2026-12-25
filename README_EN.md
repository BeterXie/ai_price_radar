<p align="center">
  <img src="apps/web/public/brand/logo-icon.png" width="96" height="96" alt="AI Price Memory Logo" />
</p>

<h1 align="center">AI Price Memory · Open-Source AI Subscription Price Tracker & API Relay Monitor</h1>

<p align="center">
  <strong>Verifiable public quotes for AI subscriptions, benchmarked against official pricing, plus hourly live health &amp; intelligence probes for AI API relays.</strong><br />
  Aggregating <strong>1,055+</strong> public storefronts and <strong>43,500+</strong> live quotes across ChatGPT Plus/Pro/Business, Claude Pro/Max, Gemini Pro/Ultra, Grok, and Cursor — alongside hourly uptime, TTFT P50, 24h Prompt Cache hit-rate, and SVG "Pelican on a Bicycle" probes across <strong>35+ API relay stations</strong>.
</p>

<p align="center">
  <a href="https://ai.pricememo.cn/">
    <img src="https://img.shields.io/badge/Live%20Site-ai.pricememo.cn-1f6f50?style=flat-square" alt="Live Site ai.pricememo.cn" />
  </a>
  <a href="https://ai.pricememo.cn/relays">
    <img src="https://img.shields.io/badge/API%20Relays-Live%20Monitor-0f766e?style=flat-square" alt="API Relay Monitor" />
  </a>
  <a href="https://ai.pricememo.cn/developers">
    <img src="https://img.shields.io/badge/Open%20API-Agent%20%2F%20MCP-2563eb?style=flat-square" alt="Open API & MCP" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/License-MIT-111827?style=flat-square" alt="MIT License" />
  </a>
  <a href="https://github.com/BeterXie/ai_price_radar/stargazers">
    <img src="https://img.shields.io/github/stars/BeterXie/ai_price_radar?style=flat-square&color=f59e0b" alt="GitHub Stars" />
  </a>
</p>

<p align="center">
  <a href="./README.md">简体中文</a> ·
  <strong>English</strong>
</p>

---

> [!NOTE]
> **Neutrality Notice**: AI Price Memory is an independent open-source project and is not affiliated with OpenAI, Anthropic, Google, xAI, Cursor, or any third-party storefront. It aggregates publicly accessible quotes and automated probe metrics only — it does not sell accounts, process payments, or guarantee third-party merchants.

<p align="center">
  <img src="docs/screenshots/01-homepage.png" alt="AI Price Memory homepage showing price trend and live catalog" width="100%" />
</p>

## Key Features

- **Comparable Price Normalization**: Separates standard subscriptions, official top-ups, full accounts, shared pools, trials, and relays so misleading 1-day trials or bait prices do not pollute headline lowest prices.
- **Cross-Store Grouping & 90-Day Price History**: Fingerprints identical listings by normalized title, delivery type, billing period, and warranty; tracks 7/30/90-day lowest price, median price, and in-stock counts.
- **Objective Store Signals**: Exposes verifiable per-shop metrics (days listed, median listing lifespan, 30-day additions/removals/price changes, abnormal low-price ratio, and public correction count) without opaque black-box scoring.
- **Hourly API Relay Probing & "Pelican Benchmark"**: Monitors 35+ API relay stations every hour for response time, ping, 7-day uptime, 24h TTFT P50, **24h Prompt Cache hit rate**, and hourly SVG 2D "pelican riding a bicycle" renderings in a sandboxed gallery.
- **Open Data, Atom Feeds & Built-in MCP Server**:
  - Public read-only REST API (`/api/v1/products`, `/api/v1/relays`, `/api/v1/corrections`)
  - Account-free price watch Atom feed (`/api/v1/watch.atom?targets=chatgpt-plus:100,claude-pro`)
  - Immutable agent snapshot feed (`/.well-known/price-radar.json`, `/data/latest.json`)
  - Zero-auth stdio **MCP Server** in [`packages/mcp-server`](./packages/mcp-server/README.md) for Claude Desktop, Cursor, and Codex
- **Self-Hostable (MIT)**: Full Docker Compose stack (Next.js 15, FastAPI, PostgreSQL 16, SQLite atomic snapshot pipeline, Playwright collector).

<p align="center">
  <img src="docs/screenshots/03-relay-pelican-monitor.png" alt="AI Price Memory API relay uptime, prompt cache hit rate, and Pelican SVG probes" width="100%" />
</p>

## Quick Start (Standalone Self-Hosting)

AI Price Memory is designed to run **completely independently of the official `ai.pricememo.cn` instance** — no external account, API key, telemetry service, or upstream SaaS dependency is required. The Docker Compose stack runs its own PostgreSQL 16 database, FastAPI backend, Next.js 15 web frontend, admin console, and open-source collectors/importers locally on your own server.

```bash
git clone https://github.com/BeterXie/ai_price_radar.git
cd ai_price_radar
cp .env.example .env
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build -d
```

Default local endpoints:

- Web UI: `http://localhost:3000`
- Admin UI: `http://localhost:3000/admin`
- OpenAPI docs: `http://localhost:8000/docs`
- Health check: `http://localhost:8000/health`

Standalone operation notes:

- **Demo bootstrap without collectors**: set `SEED_DEMO_DATA=true` in `.env` to populate local demo data immediately without connecting to any remote service.
- **Own data collection**: configure your own storefronts and API relays in the self-hosted Admin UI and run the included collectors/importers against your own PostgreSQL instance (see [docs/COLLECTOR_DEPLOY.md](./docs/COLLECTOR_DEPLOY.md) and [docs/QUICK_DEPLOY.md](./docs/QUICK_DEPLOY.md)).
- **Self-hosted MCP endpoint**: point the built-in MCP server at your own instance by setting `AI_PRICE_MEMORY_BASE_URL=http://localhost:8000` (or your own domain) instead of `https://ai.pricememo.cn`.

## Built-in Read-Only MCP Server

Query live AI subscription pricing, 90-day history, and API relay health directly from Claude Desktop, Cursor, or any MCP-compatible client:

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

See [`packages/mcp-server/README.md`](./packages/mcp-server/README.md) for all 5 tools, environment variables, and verification tests.

### Try on Glama

[![AI Price Memory MCP server – quality and maintenance score on Glama](https://glama.ai/mcp/servers/BeterXie/ai_price_radar/badges/card.svg)](https://glama.ai/mcp/servers/BeterXie/ai_price_radar)

Visit the [AI Price Memory MCP server listing on Glama](https://glama.ai/mcp/servers/BeterXie/ai_price_radar) to:

- browse the server's tools and check its quality score
- test the server online using [MCP Inspector](https://glama.ai/mcp/inspector) before installing locally

## Tech Stack

- **Web**: Next.js 15, React 19, Tailwind CSS 4
- **API**: FastAPI, SQLAlchemy 2, Pydantic
- **Data & Collectors**: PostgreSQL 16, SQLite atomic snapshots, Python, Playwright Chromium
- **MCP**: Node.js ESM (`>= 18`), zero external runtime dependencies
- **Deployment**: Docker Compose, Caddy, systemd

## Links

- Live Site: https://ai.pricememo.cn/
- API Relay Monitor: https://ai.pricememo.cn/relays
- Developer & Agent API Docs: https://ai.pricememo.cn/developers
- Methodology: https://ai.pricememo.cn/methodology
- Full Chinese Documentation: [README.md](./README.md)

## License

Released under the [MIT License](LICENSE). Third-party trademarks, product names, and storefront listings remain the property of their respective owners.
