# v3.9.115 — Skills navigation feedback

The article's “返回技能与实验室” link previously waited silently for a client-side navigation response. A controlled stalled-request check on v3.9.114 reproduced the unchanged article, URL and link label. Healthy production requests currently succeed; available timeout logs cannot identify the affected user's exact request.

The return link now performs a native document navigation. The skills error page has the same independent return path, and the skills route displays a loading status while awaiting data.

The release audit also identified the QQ bridge's existing `ws` lock as vulnerable to [GHSA-37g9-w4hg-h9qr](https://github.com/advisories/GHSA-37g9-w4hg-h9qr). Update only that transitive lock to the upstream-fixed 8.23.0, within the SDK's existing `^8.21.0` range.

Validation: TypeScript check, 223 Web tests, 1,583 API tests (11 environment-dependent skips), and Edge checks with stalled navigation, a 3.5-second API delay, a failed list request and keyboard recovery.

Deploy from the v3.9.114 production base through QUICK_DEPLOY.md and MULTI_BRAND_DEPLOY.md after CI passes. No database migration. Rebuild API, Web frontends and importer; preserve COLLECTOR_RELEASE=3.9.114 and existing collection settings. Roll back application images if necessary, without reverting the database or the 16688 domain migration.
