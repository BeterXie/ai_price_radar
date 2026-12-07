import test from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { skillImage, skillJsonLd } from "../lib/skill-seo.ts";
import { JsonLd } from "../components/structured-data.tsx";

const skill = { slug: "test-article", title: "A </script> title", summary: "Full summary", subtitle: "",
  created_at: "2026-12-01T01:00:00Z", updated_at: "2026-12-07T01:00:00Z", author_name: "Author",
  author_url: "https://example.com/author", tags: ["AI"], content_markdown: "![Cover](https://example.com/cover.jpg)" };

test("article metadata carries editorial dates, author and safe cover", () => {
  const data = skillJsonLd(skill);
  assert.equal(data.datePublished, skill.created_at);
  assert.equal(data.dateModified, skill.updated_at);
  assert.equal(data.author.name, "Author");
  assert.deepEqual(data.image, ["https://example.com/cover.jpg"]);
  const html = renderToStaticMarkup(React.createElement(JsonLd, { data }));
  assert.ok(html.includes("\\u003c/script>"));
  assert.equal((html.match(/<\/script>/g) || []).length, 1);
  assert.ok(skillImage({ ...skill, content_markdown: "![x](javascript:alert)" }).endsWith("/opengraph-image"));
  for (const path of ["/\\[", "/%5c[", "/%ZZ", "//evil.invalid/x"]) {
    assert.ok(skillImage({ ...skill, content_markdown: `![x](${path})` }).endsWith("/opengraph-image"));
  }
  assert.ok(skillImage({ ...skill, content_markdown: "![x](/cover.png)" }).endsWith("/cover.png"));
});
