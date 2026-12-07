# v3.9.120

Skill/article pages now use ISR with full article HTML and SEO metadata. Publishing, editing, renaming, hiding and deleting content queue durable invalidation and prewarming; failures retry and concurrent edits stay queued. Browser views and copies preserve the editorial modification timestamp.

OpenAI/Gemini sponsor regions support ordered responsive card groups. DStar gets contextual campaign copy and a distinctive compact card, with its exact affiliate/promo URL. The campaign script preserves existing sponsors and creates the requested homepage/relay placement order.

No schema migration, crawler or pipeline change. Follow QUICK_DEPLOY.md for API/Web/importer deployment. Set the same independent random CONTENT_REVALIDATE_KEY on API and Web (at least 32 printable non-whitespace ASCII characters), with CONTENT_WEB_URL=http://172.18.0.4:3000. After Web is healthy, POST /api/v1/admin/skill-publications/rebuild and wait for the pending queue to clear. See docs/ARTICLE_PUBLICATION.md.

Apply scripts/configure_dstar_sponsor.py with --apply and a unique --backup path inside the API container, then verify homepage third, relay sponsorship fourth, and OpenAI/Gemini contextual cards. Keep retired brand containers stopped and preserve the pinned collector release.
