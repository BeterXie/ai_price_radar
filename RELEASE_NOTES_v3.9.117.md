# v3.9.117 — Complete large-shop detection recovery

Real acceptance checks after v3.9.116 identified another bound: valid 16688 listings measured 1,282,426 bytes for S122915, 4,446,090 bytes for S440585 and 1,474,933 bytes for S601497, exceeding the detector's 1 MiB per-response budget. Use the collector's existing 5 MiB response / 20 MiB task limits only for known official 16688 hosts. Keep the 60-second deadline, shared pacing, pinned public IP and TLS verification. Generic unknown sites retain their smaller bounds.

Candidate qualification now uses the same verified API origin as intake detection and collection, while source URLs and identities remain unchanged.

No schema or collector-protocol migration. Deploy as the collector-only rollout described in COLLECTOR_DEPLOY.md: build the three Oracle images from this clean CI-passing tag, wait for its active batch to finish, preserve the existing proxy rules and secrets, update the host and Oracle COLLECTOR_RELEASE pins, and restart through the existing systemd firewall dependency. Main API, Web and importer can remain on v3.9.116, which already includes the LDXP completion fix. Verify real large-shop intake and successful publication.
