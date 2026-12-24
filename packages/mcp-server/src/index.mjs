#!/usr/bin/env node
import { createInterface } from "node:readline";
import { createMcpHandler } from "./server.mjs";

const handleMessage = createMcpHandler();

const rl = createInterface({
  input: process.stdin,
  crlfDelay: Infinity,
});

function writeMessage(payload) {
  process.stdout.write(`${JSON.stringify(payload)}\n`);
}

let chain = Promise.resolve();

rl.on("line", (line) => {
  const trimmed = line.trim();
  if (!trimmed) return;

  chain = chain.then(async () => {
    let parsed;
    try {
      parsed = JSON.parse(trimmed);
    } catch {
      writeMessage({
        jsonrpc: "2.0",
        id: null,
        error: { code: -32700, message: "Parse error: invalid JSON" },
      });
      return;
    }

    try {
      const response = await handleMessage(parsed);
      if (response !== null) {
        writeMessage(response);
      }
    } catch (error) {
      process.stderr.write(`[ai-price-memory-mcp] unhandled error: ${error?.stack || error}\n`);
      if (Object.prototype.hasOwnProperty.call(parsed, "id")) {
        writeMessage({
          jsonrpc: "2.0",
          id: parsed.id,
          error: { code: -32603, message: "Internal server error" },
        });
      }
    }
  });
});

rl.on("close", () => {
  chain.finally(() => process.exit(0));
});
