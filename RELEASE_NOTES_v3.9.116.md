# v3.9.116 — Restore shop intake completion

16688 now returns HTTP 301 from `https://www.16688.store/shopApi/shop/detail` to the same endpoint on `www.16688.com.cn`. The verified target returns public shop data, while the collector correctly refuses redirects. Request the known official API origin directly and keep public source identities unchanged. Alias submissions still resolve to the canonical merchant number.

The LDXP inventory command also published product quotes without running the existing intake completion step. Reuse that step only after a successful publication, retaining attempt checks, published-offer checks and dry-run protection.

No schema or URL-data migration. Follow QUICK_DEPLOY.md and COLLECTOR_DEPLOY.md. A collector-only rollout may precede the main application release: wait for the active remote batch to publish, preserve existing state, build collector/detector/egress-gateway from this tag, regenerate the dedicated proxy configuration with the existing subscription and keys while stopped, validate it, then restart via the existing firewall-dependent systemd unit and coordinate COLLECTOR_RELEASE. This does not deploy the main inventory-command fix until the main application/importer rollout is completed.

For the main application rollout, shared_http changes require source-detector, crawler and importer rebuilds in addition to the API and Web frontends. Keep the current 16688 public URLs and database data, and verify a complete publication plus real newly submitted stores before completion. Do not treat a successful detection as a published shop.

Intake operations exclude price-comparison aggregators: the reviewed biwu.ai candidate was rejected because it republishes other merchants' prices rather than selling directly.
