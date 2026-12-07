# v3.9.121

The relay page returned all sponsor cards in its HTML, but EasyList's generic `.ad-slot` cosmetic filter hid their parent container. Use project-prefixed presentation classes for shared placements and cards, updating every matching CSS selector. Keep the visible sponsorship label, configured destinations, existing order and admin disable controls.

No database migration, collector change or campaign-data update. Follow QUICK_DEPLOY.md for API/Web/importer release; preserve the independent article publication key and pinned collector release, keep retired brand sites stopped, and prewarm all article pages after the Web switch.

Acceptance includes applying the exact `.ad-slot, .ad-card { display:none!important }` rules in a browser, checking that all five relay sponsor cards remain visible with their labels and links, and confirming the unfiltered layout is unchanged. Custom site-specific blocking rules are outside this targeted fix.

The same rule also affects the shop-submission placement, which uses the shared container and is covered by this fix. The homepage, OpenAI/Gemini/Claude brand pages, and OpenAI/Gemini quote-detail dialogs use separate sponsorship components; their cards remained visible when the same filter was applied during the production-page audit.
