# v3.9.125

Change the 2FA bulk-import button text from “批量导入（兼容 2fa.fun 格式）” to “批量导入”, as requested. This is a label-only UI change; import behavior and stored entries are unchanged.

No database migration or crawler/pipeline change. Follow QUICK_DEPLOY.md and restore all nine active production timers, including the 24-hour public snapshot retention timer. Preserve the current collector release and article-publication settings, and prewarm articles after the Web switch.
