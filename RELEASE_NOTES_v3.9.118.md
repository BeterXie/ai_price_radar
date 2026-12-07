# v3.9.118

After an operator verifies and corrects a 16688 shop's public vanity URL, the next import preserves that official link while continuing to use the existing numeric merchant identity. Prices, inventory and offer IDs continue to update normally. Foreign origins, query-bearing links and mismatched numeric merchant URLs do not receive this preservation behavior.

This release retains the four brand sites' retirement. No database migration is required. Follow QUICK_DEPLOY.md: rebuild API, main Web, importer and source-detector (includes the pending v3.9.117 detector fixes); keep all four brand Web services stopped. A complete publication is required because the importer changed.

Reports 24–26 are handled as separately verified data corrections. Do not hard-code the prices or merchant alias from those reports into application code.
