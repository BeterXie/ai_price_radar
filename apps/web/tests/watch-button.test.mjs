import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  ANONYMOUS_WATCHLIST_KEY,
  addCloudReminder,
  removeReminder,
  saveCloudTarget,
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

test("a stale tab adds only when missing and retains a pending anonymous target, even an empty one", async () => {
  for (const threshold of ["", "65.55"]) {
    const slug = "chatgpt-plus";
    const env = installMockBrowser({
      [ANONYMOUS_WATCHLIST_KEY]: JSON.stringify([{ slug, name: "Plus", added_at: "today", threshold }]),
    });
    try {
      globalThis.fetch = async (_url, init) => {
        assert.equal(init.headers["X-Expected-User-Id"], "17");
        assert.equal(init.method, "POST");
        assert.deepEqual(JSON.parse(init.body), { product_slug: slug, create_only: true, target_price: threshold || null });
        return Response.json({ product_slug: slug, target_price: "59.00", notify_bot: false });
      };
      const saved = await addCloudReminder(slug, "85", 17);
      assert.equal(saved.target_price, "59.00");
      assert.equal(saved.notify_bot, false);
      assert.deepEqual(readAnonymousWatchlist(), []);
    } finally {
      env.restore();
    }
  }
});

test("cancelling or updating a subscription clears only the affected pending migration", async () => {
  const items = ["chatgpt-plus", "claude-pro"].map(slug => ({
    slug, name: slug, added_at: "today", threshold: "100", pendingThresholdSync: true,
  }));
  const env = installMockBrowser({ [ANONYMOUS_WATCHLIST_KEY]: JSON.stringify(items) });
  try {
    const methods = [];
    globalThis.fetch = async (_url, init) => {
      assert.equal(init.headers["X-Expected-User-Id"], "12");
      methods.push(init.method);
      return Response.json({ success: true });
    };
    await removeReminder("chatgpt-plus", 12);
    assert.deepEqual(readAnonymousWatchlist().map(item => item.slug), ["claude-pro"]);
    await saveCloudTarget("claude-pro", "75", 12);
    assert.deepEqual(readAnonymousWatchlist(), []);
    assert.equal(await migrateAnonymousWatchlistToCloud(12), 0);
    assert.deepEqual(methods, ["DELETE", "PATCH"]);
  } finally {
    env.restore();
  }
});

test("a timed out mutation reconciles once with the same account without resending", async () => {
  const env = installMockBrowser();
  const slug = "chatgpt-plus";
  try {
    const methods = [];
    globalThis.fetch = async (_url, init) => {
      assert.equal(init.headers["X-Expected-User-Id"], "17");
      methods.push(init.method || "GET");
      if (init.method) throw new DOMException("waiting", init.method === "DELETE" ? "AbortError" : "TimeoutError");
      return Response.json({ items: [{ product_slug: slug, target_price: "34.00" }] });
    };
    assert.equal((await saveCloudTarget(slug, "34", 17)).target_price, "34.00");
    await assert.rejects(saveCloudTarget(slug, "75", 17), /尚未确认/);
    await assert.rejects(removeReminder(slug, 17), /尚未确认/);
    assert.deepEqual(methods, ["PATCH", "GET", "PATCH", "GET", "DELETE", "GET"]);
  } finally {
    env.restore();
  }
});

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

    const first = await migrateAnonymousWatchlistToCloudDetailed();
    assert.deepEqual(first, { attempted: 1, succeeded: 0, failed: 1 }, "failed reconciliation PATCH reports item as failed so UI does not claim full sync");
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

test("initial failed pendingThresholdSync PATCH does not double-PATCH in the same flight and reports error on GET failure", async () => {
  const env = installMockBrowser({
    [ANONYMOUS_WATCHLIST_KEY]: JSON.stringify([
      { slug: "claude-pro", name: "Claude Pro", threshold: "95", added_at: "2026-12-09T00:00:00Z", pendingThresholdSync: true },
    ]),
  });
  try {
    // 1. Transient GET failure reports error: true explicitly so /watchlist can warn the user.
    globalThis.fetch = async () => new Response("server down", { status: 503 });
    const errRes = await migrateAnonymousWatchlistToCloudDetailed();
    assert.deepEqual(errRes, { attempted: 0, succeeded: 0, failed: 0, error: true });
    assert.equal(readAnonymousWatchlist().length, 1);

    // 2. Existing cloud item with pendingThresholdSync fails initial PATCH -> only 1 PATCH attempt per flight.
    let patchCalls = 0;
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
        patchCalls += 1;
        if (patchCalls === 1) return new Response("busy", { status: 503 });
        return new Response(JSON.stringify({ id: 1, product_slug: "claude-pro", product_name: "Claude Pro", target_price: "95", created_at: "2026-12-09T00:00:00Z" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      throw new Error(`Unexpected fetch ${url}`);
    };

    const failPass = await migrateAnonymousWatchlistToCloudDetailed();
    assert.deepEqual(failPass, { attempted: 1, succeeded: 0, failed: 1 });
    assert.equal(patchCalls, 1, "must not immediately retry a failed initial pendingThresholdSync PATCH inside the same flight");
    assert.equal(readAnonymousWatchlist()[0].pendingThresholdSync, true);

    const retryPass = await migrateAnonymousWatchlistToCloudDetailed();
    assert.deepEqual(retryPass, { attempted: 1, succeeded: 1, failed: 0 });
    assert.equal(patchCalls, 2);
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
  const timeline = [];
  let tail = Promise.resolve();
  let lockSeq = 0;
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: {
      locks: {
        request(_name, { signal }, callback) {
          assert.equal(signal.aborted, false);
          const id = ++lockSeq;
          const run = tail.then(async () => {
            timeline.push(`enter:${id}`);
            try {
              return await callback();
            } finally {
              timeline.push(`exit:${id}`);
            }
          });
          tail = run.catch(() => {});
          return run;
        },
      },
    },
  });
  try {
    let releaseFirstPatch;
    const firstPatchStarted = new Promise((resolve) => {
      releaseFirstPatch = resolve;
    });
    let unblockFirstPatch;
    const firstPatchGate = new Promise((resolve) => {
      unblockFirstPatch = resolve;
    });
    const writes = [];
    globalThis.fetch = async (url, init = {}) => {
      if (String(url).includes("/api/v1/user/subscriptions") && (!init.method || init.method === "GET")) {
        timeline.push("get");
        return new Response(JSON.stringify({
          items: [{ id: 1, product_slug: "claude-pro", product_name: "Claude Pro", target_price: "120", created_at: "2026-12-09T00:00:00Z" }],
          count: 1,
          email_bound: false,
          bot_bound: false,
        }), { status: 200, headers: { "Content-Type": "application/json" } });
      }
      if (String(url).includes("/api/v1/user/subscriptions/claude-pro") && init.method === "PATCH") {
        const body = JSON.parse(String(init.body));
        timeline.push(`patch:${body.target_price}`);
        if (writes.length === 0) {
          releaseFirstPatch();
          await firstPatchGate;
        }
        writes.push(body.target_price);
        return new Response(JSON.stringify({ id: 1, product_slug: "claude-pro", product_name: "Claude Pro", target_price: body.target_price, created_at: "2026-12-09T00:00:00Z" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      throw new Error(`Unexpected fetch ${url}`);
    };

    // Load a separate module instance to simulate a second browser tab with independent pendingMigration state.
    const tab2 = await import("../components/watch-button.tsx?tab=2");
    const flight1 = migrateAnonymousWatchlistToCloudDetailed();
    await firstPatchStarted;
    // Start Tab 2 while Tab 1 holds the lock mid-PATCH.
    const flight2 = tab2.migrateAnonymousWatchlistToCloudDetailed();
    await Promise.resolve();
    assert.deepEqual(timeline, ["enter:1", "get", "patch:95"], "Tab 2 must not enter lock or read before Tab 1 finishes");
    unblockFirstPatch();

    const [res1, res2] = await Promise.all([flight1, flight2]);
    assert.deepEqual(res1, { attempted: 1, succeeded: 1, failed: 0 });
    assert.deepEqual(res2, { attempted: 0, succeeded: 0, failed: 0 }, "Tab 2 sees cleared local storage after Tab 1 releases lock");
    assert.deepEqual(writes, ["95"]);
    assert.deepEqual(timeline, ["enter:1", "get", "patch:95", "exit:1", "enter:2", "exit:2"]);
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
