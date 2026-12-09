import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  normalizeWatchThreshold,
  WatchButton,
  watchItemsToMigrate,
} from "../components/watch-button.tsx";

test("normalizeWatchThreshold validates positive prices and allows empty threshold", () => {
  assert.equal(normalizeWatchThreshold(""), "");
  assert.equal(normalizeWatchThreshold("  "), "");
  assert.equal(normalizeWatchThreshold("88.5"), "88.5");
  assert.equal(normalizeWatchThreshold("0"), null);
  assert.equal(normalizeWatchThreshold("-10"), null);
  assert.equal(normalizeWatchThreshold("12.345"), null);
  assert.equal(normalizeWatchThreshold("abc"), null);
});

test("watchItemsToMigrate filters out slugs already subscribed in the cloud", () => {
  const local = [
    { slug: "chatgpt-plus", name: "ChatGPT Plus", threshold: "99", added_at: "2026-12-09T00:00:00Z" },
    { slug: "claude-pro", name: "Claude Pro", threshold: "120", added_at: "2026-12-09T00:00:00Z" },
  ];
  const cloud = [{ product_slug: "chatgpt-plus" }];
  const result = watchItemsToMigrate(local, cloud);
  assert.equal(result.length, 1);
  assert.equal(result[0].slug, "claude-pro");
});

test("WatchButton renders enabled one-click price alert button on SSR", () => {
  const html = renderToStaticMarkup(
    createElement(WatchButton, {
      slug: "chatgpt-pro-100",
      name: "ChatGPT Pro 100",
      suggestedPrice: "180",
      compact: true,
    })
  );
  assert.match(html, /降价提醒/);
  assert.doesNotMatch(html, /disabled/);
});
