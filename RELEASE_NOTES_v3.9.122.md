# v3.9.122

Historical public snapshots consumed about 29.7 GB as uncompressed JSON. Add lossless gzip storage for historical snapshots while preserving their original JSON URLs and decoded response bytes. Responses stream in bounded chunks, retain conditional ETag/immutable caching, and keep open reads valid during archival.

The maintenance tool verifies every decompressed byte before removing the plain copy, holds the existing refresh lock and excludes the current/recent snapshots. No database migration or crawler/pipeline change. Deploy API/Web/importer through QUICK_DEPLOY.md, then follow STORAGE_MAINTENANCE.md. Preserve the pinned collector release and article-publication key, prewarm articles, and keep retired brand sites stopped.

Rollback constraint: restore archived `.json` files before switching to an API older than this release. Source rollback archives now exclude the separate persistent public-data directory to avoid repeatedly backing up its history as source code.
