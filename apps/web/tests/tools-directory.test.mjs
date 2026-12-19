import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { normalizeToolScope, toolDirectoryHref, toolScopeFromFilter } from "../lib/ai-tools.ts";

const WEB_ROOT = new URL("..", import.meta.url);

test("AI tool category filters serialize to restorable directory URLs", () => {
  const quote = toolDirectoryHref("可查报价", " ChatGPT ", "");
  assert.deepEqual(
    Object.fromEntries(new URL(quote, "https://ai.pricememo.cn").searchParams),
    { filter: "可查报价", q: "ChatGPT" },
  );
  const saved = toolDirectoryHref("我的收藏", "", "filter=可查报价");
  assert.equal(new URL(saved, "https://ai.pricememo.cn").searchParams.get("filter"), "我的收藏");
  assert.equal(toolDirectoryHref("全部"), "/tools");
});

test("Skills stays an in-page category and keeps useful search filters while clearing pagination", () => {
  const url = toolDirectoryHref(
    "Skills 技能库",
    "  browser  ",
    "category=skills&tag=automation&model=Claude&page=4&view=card",
  );
  const params = new URL(url, "https://ai.pricememo.cn").searchParams;
  assert.equal(new URL(url, "https://ai.pricememo.cn").pathname, "/tools");
  assert.deepEqual(Object.fromEntries(params), {
    category: "skills", tag: "automation", model: "Claude", view: "card", q: "browser",
  });
  assert.equal(toolDirectoryHref("Skills 技能库", "", "category=skills&q=browser"),
    "/tools?category=skills");
  assert.equal(toolScopeFromFilter("可查报价"), "可查报价");
  assert.equal(toolScopeFromFilter("对话助手"), "对话助手");
  assert.equal(toolScopeFromFilter("unknown"), "全部");
  assert.equal(normalizeToolScope("skills"), "Skills 技能库");
  assert.equal(normalizeToolScope("tools"), "全部");
  assert.equal(normalizeToolScope("搜索研究"), "搜索研究");
});

test("directory filter changes keep the mounted favorite state and embedded skills have an error boundary", async () => {
  const [page, directory, toolError] = await Promise.all([
    readFile(new URL("app/tools/page.tsx", WEB_ROOT), "utf8"),
    readFile(new URL("app/tools/ai-tool-directory.tsx", WEB_ROOT), "utf8"),
    readFile(new URL("app/tools/error.tsx", WEB_ROOT), "utf8"),
  ]);
  assert.doesNotMatch(page, /<AiToolDirectory\s+key=/);
  assert.match(directory, /setScope\(syncedScope\)/);
  assert.match(directory, /setQuery\(initialQuery\)/);
  assert.match(toolError, /AI 工具暂时无法读取/);
  assert.match(toolError, /打开 Skills 技能库/);
});
