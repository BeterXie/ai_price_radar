# v3.9.124

Keep only the last 24 hours of public snapshot files and matching catalog summaries, always preserving IDs referenced by the current catalog and alert pointers. This follows the requested one-day retention policy; old snapshot URLs return 404 after cleanup.

The maintenance command validates pointers and directories before deleting, only targets regular snapshot JSON/gzip files, and shares the existing publication lock. A fifteen-minute systemd timer skips cleanup while publishing is active. Database history, current quotes, article caches and backups remain intact.

Deploy from v3.9.123 through QUICK_DEPLOY.md. There are no database migrations or crawler/pipeline changes. Restore the existing eight timers after acceptance, then enable the ninth snapshot-retention timer. Keep the pinned collector version and article-publication configuration and prewarm articles after the Web switch.
