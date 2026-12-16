import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { THEME_COOKIE, themeInitScript } from "../lib/theme.ts";

// node:test isolates each file. Set the site before its first module load.
process.env.NEXT_PUBLIC_SITE_ID = "pricememo";
const { SiteFooter } = await import("../components/site-footer.tsx");
const { GITHUB_REPOSITORY_URL, BUSINESS_EMAIL } = await import("../lib/community.ts");

test("theme bootstrap uses the system unless this visitor saved an explicit theme", () => {
  function initial(cookie, dark) {
    const dataset = {};
    runInNewContext(themeInitScript, {
      document: { cookie, documentElement: { dataset } },
      matchMedia: () => ({ matches: dark }),
    });
    return [dataset.themeMode, dataset.theme];
  }
  assert.deepEqual(initial("", false), ["system", "light"]);
  assert.deepEqual(initial("", true), ["system", "dark"]);
  assert.deepEqual(initial(`other=dark; ${THEME_COOKIE}=light`, true), ["light", "light"]);
  assert.deepEqual(initial(`${THEME_COOKIE}=dark`, false), ["dark", "dark"]);
  assert.deepEqual(initial(`${THEME_COOKIE}=unknown`, true), ["system", "dark"]);
});

test("footer keeps three link groups and does not reserve space for disabled promotions", () => {
  const footer = advertiseEnabled => renderToStaticMarkup(createElement(SiteFooter, { advertiseEnabled }));
  const standard = footer(false);
  assert.equal((standard.match(/<ul>/g) || []).length, 3);
  for (const page of ["products", "guides", "shops/submit", "privacy", "security"]) {
    assert.ok(standard.includes(`href="/${page}"`));
  }
  assert.doesNotMatch(standard, /href="\/advertise"|mailto:/);
  if (!GITHUB_REPOSITORY_URL) assert.doesNotMatch(standard, /class="footer-actions"/);
  const promoted = footer(true);
  assert.equal((promoted.match(/href="\/advertise"/g) || []).length, 1);
  assert.equal(promoted.includes("mailto:"), Boolean(BUSINESS_EMAIL));
});
