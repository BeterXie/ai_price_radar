# v3.9.119

Complete the verified 16688 shop-link correction at the public API rendering boundary: official `.com.cn/shop/{alias}` links keep their verified origin instead of being rewritten to `.store`. Numeric shop and product identities retain the established normalization and URL safety checks.

Includes v3.9.118 importer alias preservation and the already-applied four-brand retirement. No database migration. Rebuild API, main Web, importer and source-detector from this tag; keep four brand Web services stopped. Verify a complete publication and reports 24–26 before release acceptance.
