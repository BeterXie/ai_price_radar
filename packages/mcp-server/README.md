# AI Price Memory MCP Server

[![AI Price Memory MCP server – quality and maintenance score on Glama](https://glama.ai/mcp/servers/BeterXie/ai_price_radar/badges/card.svg)](https://glama.ai/mcp/servers/BeterXie/ai_price_radar)

Read-only Model Context Protocol (MCP) server for [AI Price Memory (`ai.pricememo.cn`)](https://ai.pricememo.cn/).

Visit the [Glama MCP Server listing](https://glama.ai/mcp/servers/BeterXie/ai_price_radar) to browse the server's tools, check its quality score, or test the server online using [MCP Inspector](https://glama.ai/mcp/inspector) before installing.

Let Claude Desktop, Cursor, Windsurf, Codex, or any MCP client query live AI subscription quotes, 90-day price history, API relay health/Prompt Cache hit rates, and immutable catalog snapshots without scraping HTML or configuring API keys.

- **Zero runtime dependencies** (Node.js `>= 18`)
- **Strictly read-only** (`GET` requests to public endpoints only; no credentials required)
- **Self-host compatible** via `AI_PRICE_MEMORY_BASE_URL`

## Available Tools

| Tool | Description |
| --- | --- |
| `list_ai_products` | List standardized AI subscription/account products with comparable lowest price, median price, store count, in-stock count, and official reference price. |
| `get_product_quotes` | Fetch grouped comparable quotes for a product slug (e.g. `chatgpt-plus`, `claude-pro`, `gemini-pro`, `cursor-pro`) with delivery type, period, warranty, stock, shop name, and source link. |
| `get_product_price_history` | Get 1–90 day daily price and inventory trend data for a product slug. |
| `list_relay_stations` | List monitored AI API relay stations sorted by 7-day availability, 24h Prompt Cache hit rate, or first-token P50 latency. |
| `get_latest_snapshot` | Fetch the `/data/latest.json` immutable snapshot pointer and agent discovery URLs. |

## Quick Start

### 1. Local Configuration (Claude Desktop / Cursor / Windsurf)

```json
{
  "mcpServers": {
    "ai-price-memory": {
      "command": "node",
      "args": ["/absolute/path/to/ai_price_radar/packages/mcp-server/src/index.mjs"],
      "env": {
        "AI_PRICE_MEMORY_BASE_URL": "https://ai.pricememo.cn"
      }
    }
  }
}
```

### 2. Run Verification Tests

```bash
npm --prefix packages/mcp-server test
```

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `AI_PRICE_MEMORY_BASE_URL` | `https://ai.pricememo.cn` | Base URL of the AI Price Memory instance (override when self-hosting). |
| `AI_PRICE_MEMORY_TIMEOUT_MS` | `15000` | Upstream HTTP request timeout in milliseconds (`1000`–`60000`). |

## Ecosystem Directory Checklist (Medium/Long-Term Distribution)

1. Publish `packages/mcp-server` to npm (`npm --prefix packages/mcp-server publish --access public`) so clients can run `npx -y ai-price-memory-mcp`; `package.json` already declares `"mcpName": "io.github.BeterXie/ai-price-memory"` matching [`server.json`](./server.json).
2. Publish to the official MCP Registry from `packages/mcp-server` via `mcp-publisher login github && mcp-publisher publish`.
3. Register the repository on [Glama MCP Servers](https://glama.ai/mcp/servers) (repo root already includes [`glama.json`](../../glama.json)) and add the Glama badge/link to README (required by `punkpeye/awesome-mcp-servers` `CONTRIBUTING.md`).
4. Submit a PR to [punkpeye/awesome-mcp-servers](https://github.com/punkpeye/awesome-mcp-servers) under the **Search / Finance / Aggregators** category in alphabetical order.
