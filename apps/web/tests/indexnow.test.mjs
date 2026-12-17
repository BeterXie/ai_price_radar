import assert from "node:assert/strict";
import test from "node:test";
import { createRequire } from "node:module";

const { GET } = createRequire(import.meta.url)("../app/indexnow-key.txt/route.ts");

test("IndexNow serves the current valid key as plain UTF-8 only", async () => {
  const previous = process.env.INDEXNOW_KEY;
  try {
    for (const bad of ["", "short", "x".repeat(129), "invalid_key", "bad\nheader"]) {
      process.env.INDEXNOW_KEY = bad;
      assert.equal(GET().status, 404);
    }
    for (const key of ["1234-abC", "a".repeat(128)]) {
      process.env.INDEXNOW_KEY = key;
      const response = GET();
      assert.equal(response.status, 200);
      assert.equal(response.headers.get("content-type"), "text/plain; charset=utf-8");
      assert.equal(await response.text(), key);
    }
  } finally {
    if (previous === undefined) delete process.env.INDEXNOW_KEY;
    else process.env.INDEXNOW_KEY = previous;
  }
});
