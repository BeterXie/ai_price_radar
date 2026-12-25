import { createApiClient } from "./client.mjs";

const SUPPORTED_PROTOCOL_VERSIONS = new Set(["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]);
const DEFAULT_PROTOCOL_VERSION = "2025-03-26";

export const SERVER_INFO = {
  name: "ai-price-memory-mcp",
  version: "0.1.0",
};

const READ_ONLY_ANNOTATIONS = {
  readOnlyHint: true,
  destructiveHint: false,
  idempotentHint: true,
  openWorldHint: true,
};

export const TOOLS = [
  {
    name: "list_ai_products",
    description:
      "List standardized AI subscription and account products from AI Price Memory (ai.pricememo.cn) with comparable lowest prices, median prices, in-stock counts, store counts, and official price references.",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      properties: {
        brand: {
          type: "string",
          description: "Optional brand filter, e.g. OpenAI, Claude, Gemini, Grok, Cursor, X.",
        },
        q: {
          type: "string",
          description: "Optional search keyword across product names and brands.",
        },
        in_stock: {
          type: "boolean",
          description: "If true, filter to products with current in-stock offers.",
        },
        sort: {
          type: "string",
          description: "Optional sort order (e.g. quality, lowest_price, updated).",
        },
        limit: {
          type: "integer",
          minimum: 1,
          maximum: 100,
          default: 20,
          description: "Maximum number of products to return (1-100).",
        },
        offset: {
          type: "integer",
          minimum: 0,
          default: 0,
          description: "Pagination offset.",
        },
      },
    },
    annotations: READ_ONLY_ANNOTATIONS,
  },
  {
    name: "get_product_quotes",
    description:
      "Fetch grouped, comparable public quotes for a specific AI product slug (e.g. chatgpt-plus, claude-pro, gemini-pro, cursor-pro), including delivery type, billing period, warranty, stock status, shop name, and source URL.",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      required: ["slug"],
      properties: {
        slug: {
          type: "string",
          description: "Standard product slug, e.g. chatgpt-plus, claude-pro, gemini-pro, grok-super, cursor-pro.",
        },
        in_stock: {
          type: "boolean",
          default: true,
          description: "If true (default), return only currently in-stock quote groups.",
        },
        delivery_type: {
          type: "string",
          description: "Optional delivery filter (e.g. account, recharge, card, session_token).",
        },
        period: {
          type: "string",
          description: "Optional service period filter (e.g. monthly, yearly).",
        },
        auto_delivery: {
          type: "boolean",
          description: "Optional filter for automated delivery offers.",
        },
        search: {
          type: "string",
          description: "Optional keyword filter within this product's quotes.",
        },
        limit: {
          type: "integer",
          minimum: 1,
          maximum: 50,
          default: 15,
          description: "Maximum number of grouped quotes to return (1-50).",
        },
        offset: {
          type: "integer",
          minimum: 0,
          default: 0,
          description: "Pagination offset.",
        },
      },
    },
    annotations: READ_ONLY_ANNOTATIONS,
  },
  {
    name: "get_product_price_history",
    description:
      "Retrieve daily aggregated comparable lowest price, median price, and in-stock counts for an AI product over the last 1 to 90 days.",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      required: ["slug"],
      properties: {
        slug: {
          type: "string",
          description: "Standard product slug, e.g. chatgpt-plus, claude-pro.",
        },
        days: {
          type: "integer",
          minimum: 1,
          maximum: 90,
          default: 30,
          description: "Number of days of history to request (1-90).",
        },
      },
    },
    annotations: READ_ONLY_ANNOTATIONS,
  },
  {
    name: "list_relay_stations",
    description:
      "List monitored AI API relay stations with hourly live probe metrics: 7-day availability, 24h success rate, 24h Prompt Cache hit rate, first-token P50 latency, ping, pricing note, and sponsorship disclosure.",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      properties: {
        only_healthy: {
          type: "boolean",
          default: false,
          description: "If true, return only stations whose latest probe status is healthy.",
        },
        sort_by: {
          type: "string",
          enum: ["availability", "cache", "latency"],
          default: "availability",
          description: "Sort stations by 7-day availability (default), 24h Prompt Cache hit rate, or lowest TTFT P50 latency.",
        },
        limit: {
          type: "integer",
          minimum: 1,
          maximum: 100,
          default: 20,
          description: "Maximum number of relay stations to return (1-100).",
        },
      },
    },
    annotations: READ_ONLY_ANNOTATIONS,
  },
  {
    name: "get_latest_snapshot",
    description:
      "Read the latest immutable AI Price Memory snapshot pointer (/data/latest.json) including snapshot_id, publication timestamp, product_count, and static snapshot URLs.",
    inputSchema: {
      type: "object",
      additionalProperties: false,
      properties: {},
    },
    annotations: READ_ONLY_ANNOTATIONS,
  },
];

function jsonRpcResult(id, result) {
  return { jsonrpc: "2.0", id, result };
}

function jsonRpcError(id, code, message) {
  return { jsonrpc: "2.0", id, error: { code, message } };
}

export function createMcpHandler(client = createApiClient()) {
  async function executeTool(name, args = {}) {
    if (args !== null && (typeof args !== "object" || Array.isArray(args))) {
      throw new Error("Tool arguments must be a JSON object.");
    }
    const safeArgs = args || {};
    switch (name) {
      case "list_ai_products":
        return await client.listProducts({
          brand: safeArgs.brand,
          q: safeArgs.q,
          inStock: safeArgs.in_stock,
          sort: safeArgs.sort,
          limit: safeArgs.limit,
          offset: safeArgs.offset,
        });
      case "get_product_quotes":
        return await client.getProductQuotes({
          slug: safeArgs.slug,
          inStock: safeArgs.in_stock ?? true,
          deliveryType: safeArgs.delivery_type,
          period: safeArgs.period,
          autoDelivery: safeArgs.auto_delivery,
          search: safeArgs.search,
          limit: safeArgs.limit,
          offset: safeArgs.offset,
        });
      case "get_product_price_history":
        return await client.getProductPriceHistory({
          slug: safeArgs.slug,
          days: safeArgs.days,
        });
      case "list_relay_stations":
        return await client.listRelayStations({
          onlyHealthy: safeArgs.only_healthy ?? false,
          sortBy: safeArgs.sort_by || "availability",
          limit: safeArgs.limit,
        });
      case "get_latest_snapshot":
        return await client.getLatestSnapshot();
      default:
        return null;
    }
  }

  return async function handleMessage(message) {
    if (!message || typeof message !== "object" || message.jsonrpc !== "2.0") {
      return jsonRpcError(null, -32600, "Invalid JSON-RPC 2.0 request");
    }

    const hasId = Object.prototype.hasOwnProperty.call(message, "id");
    const { id, method, params } = message;

    // Notifications (no id) must never produce a response.
    if (!hasId) {
      return null;
    }

    if (method === "initialize") {
      const requested = params?.protocolVersion;
      const protocolVersion = SUPPORTED_PROTOCOL_VERSIONS.has(requested)
        ? requested
        : DEFAULT_PROTOCOL_VERSION;
      return jsonRpcResult(id, {
        protocolVersion,
        capabilities: {
          tools: { listChanged: false },
        },
        serverInfo: SERVER_INFO,
      });
    }

    if (method === "ping") {
      return jsonRpcResult(id, {});
    }

    if (method === "tools/list") {
      return jsonRpcResult(id, { tools: TOOLS });
    }

    if (method === "tools/call") {
      const toolName = params?.name;
      if (typeof toolName !== "string" || !TOOLS.some((t) => t.name === toolName)) {
        return jsonRpcError(id, -32602, `Unknown tool: ${String(toolName)}`);
      }
      try {
        const data = await executeTool(toolName, params?.arguments);
        return jsonRpcResult(id, {
          content: [{ type: "text", text: JSON.stringify(data, null, 2) }],
          isError: false,
        });
      } catch (error) {
        return jsonRpcResult(id, {
          content: [
            {
              type: "text",
              text: JSON.stringify({ error: error?.message || String(error) }, null, 2),
            },
          ],
          isError: true,
        });
      }
    }

    return jsonRpcError(id, -32601, `Method not found: ${String(method)}`);
  };
}
