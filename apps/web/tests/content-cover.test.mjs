import assert from "node:assert/strict";
import test from "node:test";
import { coverSource } from "../components/skills/content-cover.tsx";

test("content images use the article's first image and fall back by topic", () => {
  const topic = { slug: "gpt-6-video-guide", kind: "article" };
  assert.deepEqual(coverSource({ ...topic, cover_url: "/article-media/intro-v1.webp" }), {
    source: "/article-media/intro-v1.webp", fallback: "/covers/guide.svg",
  });
  assert.deepEqual(coverSource({ slug: "model-benchmark", kind: "benchmark", cover_url: "" }), {
    source: null, fallback: "/covers/benchmark.svg",
  });
  assert.deepEqual(coverSource({ slug: "model-pk", kind: "pk", cover_url: "" }), {
    source: null, fallback: "/covers/comparison.svg",
  });
  assert.deepEqual(coverSource({ slug: "meta-muse-guide", kind: "article", cover_url: "" }), {
    source: null, fallback: "/covers/muse.svg",
  });
});

test("cover sources reject unsafe or unsupported article URLs", () => {
  for (const cover_url of [
    "javascript:alert(1)", "http://example.com/cover.jpg",
    "https://user:password@example.com/cover.jpg", "//example.com/cover.jpg",
    "/article-media/../private.jpg", "/article-media/animation.mp4",
  ]) {
    const result = coverSource({ slug: "ordinary-news", kind: "article", cover_url });
    assert.equal(result.source, null, cover_url);
    assert.equal(result.fallback, "/covers/news.svg");
  }
  assert.equal(
    coverSource({ slug: "ordinary-news", kind: "article", cover_url: "https://example.com/first.jpg" }).source,
    "https://example.com/first.jpg",
  );
});
