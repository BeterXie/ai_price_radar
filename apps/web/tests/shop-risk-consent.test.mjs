import test from "node:test";
import assert from "node:assert/strict";
import {
  SHOP_RISK_DISMISSED_KEY,
  dismissShopRiskToday,
  extractTargetHost,
  isMiddleMouseButton,
  isSafeExternalShopUrl,
  isShopRiskDismissedToday,
  todayDateKey,
} from "../lib/shop-risk-consent.ts";

function memoryStorage() {
  const map = new Map();
  return {
    getItem(key) {
      return map.has(key) ? map.get(key) : null;
    },
    setItem(key, value) {
      map.set(key, String(value));
    },
  };
}

test("shop risk consent is scoped to the current calendar day", () => {
  const storage = memoryStorage();
  const day1 = new Date(2026, 11, 7, 10, 0, 0);
  const day1Night = new Date(2026, 11, 7, 23, 59, 0);
  const day2 = new Date(2026, 11, 8, 0, 1, 0);

  assert.equal(isShopRiskDismissedToday(storage, day1), false);
  dismissShopRiskToday(storage, day1);
  assert.equal(storage.getItem(SHOP_RISK_DISMISSED_KEY), todayDateKey(day1));
  assert.equal(isShopRiskDismissedToday(storage, day1Night), true);
  assert.equal(isShopRiskDismissedToday(storage, day2), false);
});

test("shop risk helpers handle null storage and middle-click detection", () => {
  assert.equal(isShopRiskDismissedToday(null), false);
  dismissShopRiskToday(null);
  assert.equal(isMiddleMouseButton(0), false);
  assert.equal(isMiddleMouseButton(1), true);
  assert.equal(isMiddleMouseButton(2), false);
});

test("shop risk url helpers allow only http(s) and extract hostname", () => {
  assert.equal(isSafeExternalShopUrl("https://pay.ldxp.cn/shop/ABC"), true);
  assert.equal(isSafeExternalShopUrl("javascript:alert(1)"), false);
  assert.equal(isSafeExternalShopUrl("not-a-url"), false);
  assert.equal(extractTargetHost("https://www.16688.store/shop/S1"), "www.16688.store");
  assert.equal(extractTargetHost("javascript:alert(1)"), "");
});
