import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import { createApiClient, normalizeBaseUrl, validateSlug } from "../src/client.mjs";
import { createMcpHandler, TOOLS } from "../src/server.mjs";

const __dirname = dirname(fileURLToPath(import.meta.url));
const ENTRYPOINT = join(__dirname, "..", "src", "index.mjs");

test("normalizeBaseUrl validates protocol and strips trailing slash", () => {
  assert.equal(normalizeBaseUrl("https://ai.pricememo.cn/"), "https://ai.pricememo.cn");
  assert.equal(normalizeBaseUrl("http://127.0.0.1:8000/"), "http://127.0.0.1:8000");
  assert.throws(() => normalizeBaseUrl("file:///etc/passwd"), /Unsupported base URL protocol/);
  assert.throws(() => normalizeBaseUrl("not-a-url"), /Invalid base URL/);
});

test("validateSlug rejects traversal and uppercase/space inputs safely", () => {
  assert.equal(validateSlug("ChatGPT-Plus"), "chatgpt-plus");
  assert.throws(() => validateSlug("../admin"), /Invalid product slug/);
  assert.throws(() => validateSlug("chatgpt/plus"), /Invalid product slug/);
  assert.throws(() => validateSlug(""), /Invalid product slug/);
});

test("MCP protocol handshake, notification silence, and unknown method/tool handling", async () => {
  const handler = createMcpHandler(
    createApiClient({
      baseUrl: "https://example.test",
      fetchImpl: async () => {
        throw new Error("should not call fetch");
      },
    })
  );

  const initRes = await handler({
    jsonrpc: "2.0",
    id: 1,
    method: "initialize",
    params: { protocolVersion: "2025-03-26" },
  });
  assert.equal(initRes.result.protocolVersion, "2025-03-26");
  assert.equal(initRes.result.serverInfo.name, "ai-price-memory-mcp");

  const notifRes = await handler({ jsonrpc: "2.0", method: "notifications/initialized" });
  assert.equal(notifRes, null);

  const listRes = await handler({ jsonrpc: "2.0", id: 2, method: "tools/list" });
  assert.equal(listRes.result.tools.length, TOOLS.length);

  const badMethod = await handler({ jsonrpc: "2.0", id: 3, method: "resources/read" });
  assert.equal(badMethod.error.code, -32601);

  const badTool = await handler({
    jsonrpc: "2.0",
    id: 4,
    method: "tools/call",
    params: { name: "nonexistent_tool", arguments: {} },
  });
  assert.equal(badTool.error.code, -32602);

  const invalidSlugRes = await handler({
    jsonrpc: "2.0",
    id: 5,
    method: "tools/call",
    params: { name: "get_product_quotes", arguments: { slug: "../../etc/passwd" } },
  });
  assert.equal(invalidSlugRes.result.isError, true);
  assert.match(invalidSlugRes.result.content[0].text, /Invalid product slug/);
});

test("End-to-end stdio subprocess test against local HTTP stub", async () => {
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, "http://127.0.0.1");
    res.setHeader("Content-Type", "application/json; charset=utf-8");

    if (url.pathname === "/api/v1/products") {
      res.end(
        JSON.stringify({
          snapshot_id: 11617,
          snapshot_at: "2026-12-24T15:34:53Z",
          total: 1,
          offer_count: 11037,
          in_stock_count: 6441,
          items: [
            {
              slug: "chatgpt-plus",
              display_name: "ChatGPT Plus",
              brand: "OpenAI",
              product_type: "subscription",
              price_currency: "CNY",
              lowest_price: "19.50",
              related_lowest_price: "11.00",
              median_price: "118.80",
              offer_count: 11037,
              in_stock_count: 6441,
              source_count: 823,
              last_updated_at: "2026-12-24T15:46:44Z",
            },
          ],
        })
      );
      return;
    }

    if (url.pathname === "/api/v1/relays") {
      res.end(
        JSON.stringify({
          items: [
            {
              id: 11,
              name: "demo-relay",
              tagline: "stable",
              price_note: "0.08起",
              billing_note: "按量/月卡",
              is_sponsored: false,
              url: "https://relay.example.test",
              health: {
                status: "healthy",
                probe_model: "gpt-6.1-sol",
                probe_protocol: "openai",
                availability_7d: 99.1,
                success_rate_24h: 100,
                cache_hit_rate_24h: 94.5,
                first_token_p50_ms: 1200,
                latency_ms: 2100,
                connect_latency_ms: 300,
                checked_at: "2026-12-24T15:25:03Z",
              },
            },
            {
              id: 12,
              name: "down-relay",
              is_sponsored: true,
              health: {
                status: "degraded",
                availability_7d: 50.0,
                cache_hit_rate_24h: 10.0,
                first_token_p50_ms: 9000,
              },
            },
          ],
        })
      );
      return;
    }

    if (url.pathname === "/data/latest.json") {
      res.end(
        JSON.stringify({
          schema_version: "price-radar.v1",
          snapshot_id: "11617",
          product_count: 89,
          stale: false,
        })
      );
      return;
    }

    res.statusCode = 404;
    res.end(JSON.stringify({ detail: "not found" }));
  });

  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();

  try {
    const child = spawn(process.execPath, [ENTRYPOINT], {
      env: { ...process.env, AI_PRICE_MEMORY_BASE_URL: `http://127.0.0.1:${port}` },
      stdio: ["pipe", "pipe", "pipe"],
    });

    const lines = [];
    let stderrText = "";
    child.stderr.on("data", (chunk) => {
      stderrText += chunk.toString("utf8");
    });

    let buffer = "";
    child.stdout.on("data", (chunk) => {
      buffer += chunk.toString("utf8");
      while (buffer.includes("\n")) {
        const idx = buffer.indexOf("\n");
        const line = buffer.slice(0, idx).trim();
        buffer = buffer.slice(idx + 1);
        if (line) lines.push(JSON.parse(line));
      }
    });

    const requests = [
      { jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2024-11-05" } },
      { jsonrpc: "2.0", method: "notifications/initialized" },
      { jsonrpc: "2.0", id: 2, method: "tools/call", params: { name: "list_ai_products", arguments: { brand: "OpenAI" } } },
      { jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "list_relay_stations", arguments: { only_healthy: true, sort_by: "cache" } } },
      { jsonrpc: "2.0", id: 4, method: "tools/call", params: { name: "get_latest_snapshot", arguments: {} } },
    ];
    for (const req of requests) {
      child.stdin.write(`${JSON.stringify(req)}\n`);
    }
    child.stdin.end();

    const exitCode = await new Promise((resolve) => child.on("close", resolve));
    assert.equal(exitCode, 0, `MCP server exited with ${exitCode}; stderr: ${stderrText}`);
    assert.equal(lines.length, 4);

    assert.equal(lines[0].id, 1);
    assert.equal(lines[0].result.serverInfo.name, "ai-price-memory-mcp");

    const products = JSON.parse(lines[1].result.content[0].text);
    assert.equal(products.items[0].slug, "chatgpt-plus");
    assert.equal(products.items[0].lowest_price, "19.50");

    const relays = JSON.parse(lines[2].result.content[0].text);
    assert.equal(relays.total, 1);
    assert.equal(relays.items[0].name, "demo-relay");
    assert.equal(relays.items[0].cache_hit_rate_24h_pct, 94.5);

    const snapshot = JSON.parse(lines[3].result.content[0].text);
    assert.equal(snapshot.snapshot_id, "11617");
    assert.equal(stderrText, "");
  } finally {
    server.close();
  }
});

test("Registry manifests (server.json, package.json, glama.json) stay valid and aligned", () => {
  const pkgRoot = join(__dirname, "..");
  const repoRoot = join(pkgRoot, "..", "..");
  const pkg = JSON.parse(readFileSync(join(pkgRoot, "package.json"), "utf8"));
  const serverManifest = JSON.parse(readFileSync(join(pkgRoot, "server.json"), "utf8"));
  const glama = JSON.parse(readFileSync(join(repoRoot, "glama.json"), "utf8"));

  assert.equal(pkg.mcpName, serverManifest.name);
  assert.match(serverManifest.name, /^[a-zA-Z0-9.-]+\/[a-zA-Z0-9._-]+$/);
  assert.equal(serverManifest.version, pkg.version);
  assert.ok(serverManifest.description.length >= 1 && serverManifest.description.length <= 100);
  assert.equal(serverManifest.packages[0].identifier, pkg.name);
  assert.equal(serverManifest.packages[0].version, pkg.version);
  assert.equal(serverManifest.packages[0].transport.type, "stdio");
  assert.equal(serverManifest.repository.subfolder, "packages/mcp-server");
  assert.ok(Array.isArray(glama.maintainers) && glama.maintainers.includes("BeterXie"));
});
