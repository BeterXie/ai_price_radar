import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  ANONYMOUS_WATCHLIST_KEY,
  migrateAnonymousWatchlistToCloud,
  migrateAnonymousWatchlistToCloudDetailed,
  normalizeWatchThreshold,
  readAnonymousWatchlist,
  WatchButton,
  watchItemsToMigrate,
} from "../components/watch-button.tsx";

function installMockBrowser(initialStore = {}, { throwOnGet = false } = {}) {
  const store = new Map(Object.entries(initialStore));
  const listeners = new Map();
  const prevWindow = globalThis.window;
  const prevFetch = globalThis.fetch;
  globalThis.window = {
    localStorage: {
      getItem(key) {
        if (throwOnGet) throw new DOMException("Storage blocked", "SecurityError");
        return store.has(key) ? store.get(key) : null;
      },
      setItem(key, value) {
        store.set(key, String(value));
      },
      removeItem(key) {
        store.delete(key);
      },
    },
    dispatchEvent(event) {
      for (const fn of listeners.get(event.type) || []) fn(event);
      return true;
    },
    addEventListener(type, fn) {
      const list = listeners.get(type) || [];
      list.push(fn);
      listeners.set(type, list);
    },
    removeEventListener(type, fn) {
      listeners.set(type, (listeners.get(type) || []).filter((item) => item !== fn));
    },
  };
  return {
    store,
    restore() {
      globalThis.window = prevWindow;
      globalThis.fetch = prevFetch;
    },
  };
}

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

test("migrateAnonymousWatchlistToCloud preserves concurrent tab additions and threshold edits", async () => {
  const initialItems = [
    { slug: "chatgpt-plus", name: "ChatGPT Plus", threshold: "99", added_at: "2026-12-09T00:00:00Z" },
    { slug: "claude-pro", name: "Claude Pro", threshold: "120", added_at: "2026-12-09T00:00:00Z" },
  ];
  const env = installMockBrowser({
    [ANONYMOUS_WATCHLIST_KEY]: JSON.stringify(initialItems),
  });
  try {
    // First call with empty storage shouldn't wedge pendingMigration.
    env.store.delete(ANONYMOUS_WATCHLIST_KEY);
    assert.equal(await migrateAnonymousWatchlistToCloud(), 0);
    env.store.set(ANONYMOUS_WATCHLIST_KEY, JSON.stringify(initialItems));

    const savedPayloads = [];
    const patchedPayloads = [];
    globalThis.fetch = async (url, init = {}) => {
      if (String(url).includes("/api/v1/user/subscriptions") && (!init.method || init.method === "GET")) {
        return new Response(JSON.stringify({ items: [], count: 0, email_bound: false, bot_bound: false }), { status: 200, headers: { "Content-Type": "application/json" } });
      }
      if (String(url).includes("/api/v1/user/subscriptions") && init.method === "POST") {
        const body = JSON.parse(String(init.body));
        savedPayloads.push(body);
        if (body.product_slug === "chatgpt-plus") {
          // Simulate another tab adding a new product and editing claude-pro's threshold mid-flight.
          env.store.set(
            ANONYMOUS_WATCHLIST_KEY,
            JSON.stringify([
              initialItems[0],
              { ...initialItems[1], threshold: "95" },
              { slug: "gemini-pro", name: "Gemini Pro", threshold: "80", added_at: "2026-12-09T00:05:00Z" },
            ])
          );
        }
        return new Response(JSON.stringify({ id: 1, product_slug: body.product_slug, product_name: body.product_slug, target_price: body.target_price, created_at: "2026-12-09T00:00:00Z" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (String(url).includes("/api/v1/user/subscriptions/") && init.method === "PATCH") {
        const body = JSON.parse(String(init.body));
        patchedPayloads.push({ url: String(url), body });
        return new Response(JSON.stringify({ id: 2, product_slug: "claude-pro", product_name: "Claude Pro", target_price: body.target_price, created_at: "2026-12-09T00:00:00Z" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      throw new Error(`Unexpected fetch ${url}`);
    };

    const migrated = await migrateAnonymousWatchlistToCloud();
    assert.equal(migrated, 2);
    assert.equal(savedPayloads.length, 2);
    assert.deepEqual(patchedPayloads, [
      { url: "/api/v1/user/subscriptions/claude-pro", body: { target_price: "95" } },
    ]);
    const remaining = readAnonymousWatchlist();
    assert.deepEqual(
      remaining.map((item) => [item.slug, item.threshold]),
      [["gemini-pro", "80"]]
    );
  } finally {
    env.restore();
  }
});

test("failed mid-flight PATCH retains pendingThresholdSync and reconciles on next migration pass", async () => {
  const initialItems = [
    { slug: "claude-pro", name: "Claude Pro", threshold: "120", added_at: "2026-12-09T00:00:00Z" },
  ];
  const env = installMockBrowser({
    [ANONYMOUS_WATCHLIST_KEY]: JSON.stringify(initialItems),
  });
  try {
    let cloudHasClaude = false;
    let patchAttempts = 0;
    const syncedTargets = [];
    globalThis.fetch = async (url, init = {}) => {
      if (String(url).includes("/api/v1/user/subscriptions") && (!init.method || init.method === "GET")) {
        const items = cloudHasClaude
          ? [{ id: 1, product_slug: "claude-pro", product_name: "Claude Pro", target_price: "120", created_at: "2026-12-09T00:00:00Z" }]
          : [];
        return new Response(JSON.stringify({ items, count: items.length, email_bound: false, bot_bound: false }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (String(url).includes("/api/v1/user/subscriptions") && init.method === "POST") {
        cloudHasClaude = true;
        // Another tab updates threshold to 95 right after POST.
        env.store.set(
          ANONYMOUS_WATCHLIST_KEY,
          JSON.stringify([{ ...initialItems[0], threshold: "95" }])
        );
        return new Response(JSON.stringify({ id: 1, product_slug: "claude-pro", product_name: "Claude Pro", target_price: "120", created_at: "2026-12-09T00:00:00Z" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (String(url).includes("/api/v1/user/subscriptions/claude-pro") && init.method === "PATCH") {
        patchAttempts += 1;
        if (patchAttempts === 1) {
          return new Response(JSON.stringify({ detail: "temporary error" }), { status: 503 });
        }
        const body = JSON.parse(String(init.body));
        syncedTargets.push(body.target_price);
        return new Response(JSON.stringify({ id: 1, product_slug: "claude-pro", product_name: "Claude Pro", target_price: body.target_price, created_at: "2026-12-09T00:00:00Z" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      throw new Error(`Unexpected fetch ${url}`);
    };

    assert.equal(await migrateAnonymousWatchlistToCloud(), 1);
    assert.equal(patchAttempts, 1, "first flight attempts PATCH once and retains pendingThresholdSync on failure");
    const afterFirst = readAnonymousWatchlist();
    assert.equal(afterFirst.length, 1);
    assert.equal(afterFirst[0].threshold, "95");
    assert.equal(afterFirst[0].pendingThresholdSync, true);

    // Second pass (e.g. from /watchlist via detailed helper) sees claude-pro already in cloud,
    // retries PATCH once because pendingThresholdSync is set, and clears local storage on success.
    const second = await migrateAnonymousWatchlistToCloudDetailed();
    assert.deepEqual(second, { attempted: 1, succeeded: 1, failed: 0 });
    assert.equal(patchAttempts, 2);
    assert.deepEqual(syncedTargets, ["95"]);
    assert.deepEqual(readAnonymousWatchlist(), []);
  } finally {
    env.restore();
  }
});

test("migration uses navigator.locks to serialize cross-tab reads and PATCH writes", async () => {
  const env = installMockBrowser({
    [ANONYMOUS_WATCHLIST_KEY]: JSON.stringify([
      { slug: "claude-pro", name: "Claude Pro", threshold: "95", added_at: "2026-12-09T00:00:00Z", pendingThresholdSync: true },
    ]),
  });
  const prevNavigatorDesc = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  const lockEvents = [];
  let tail = Promise.resolve();
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: {
      locks: {
        request(name, callback) {
          lockEvents.push(`request:${name}`);
          const run = tail.then(async () => {
            lockEvents.push("enter");
            try {
              return await callback();
            } finally {
              lockEvents.push("exit");
            }
          });
          tail = run.catch(() => {});
          return run;
        },
      },
    },
  });
  try {
    const writes = [];
    globalThis.fetch = async (url, init = {}) => {
      if (String(url).includes("/api/v1/user/subscriptions") && (!init.method || init.method === "GET")) {
        return new Response(JSON.stringify({
          items: [{ id: 1, product_slug: "claude-pro", product_name: "Claude Pro", target_price: "120", created_at: "2026-12-09T00:00:00Z" }],
          count: 1,
          email_bound: false,
          bot_bound: false,
        }), { status: 200, headers: { "Content-Type": "application/json" } });
      }
      if (String(url).includes("/api/v1/user/subscriptions/claude-pro") && init.method === "PATCH") {
        const body = JSON.parse(String(init.body));
        writes.push(body.target_price);
        return new Response(JSON.stringify({ id: 1, product_slug: "claude-pro", product_name: "Claude Pro", target_price: body.target_price, created_at: "2026-12-09T00:00:00Z" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      throw new Error(`Unexpected fetch ${url}`);
    };

    const result = await migrateAnonymousWatchlistToCloudDetailed();
    assert.deepEqual(result, { attempted: 1, succeeded: 1, failed: 0 });
    assert.deepEqual(writes, ["95"]);
    assert.deepEqual(lockEvents, ["request:ai-price-radar:watchlist-migration:v1", "enter", "exit"]);
    assert.deepEqual(readAnonymousWatchlist(), []);
  } finally {
    if (prevNavigatorDesc) Object.defineProperty(globalThis, "navigator", prevNavigatorDesc);
    else delete globalThis.navigator;
    env.restore();
  }
});

test("readAnonymousWatchlist and migration absorb localStorage SecurityError gracefully", async () => {
  const env = installMockBrowser({}, { throwOnGet: true });
  try {
    assert.deepEqual(readAnonymousWatchlist(), []);
    assert.equal(await migrateAnonymousWatchlistToCloud(), 0);
  } finally {
    env.restore();
  }
});
