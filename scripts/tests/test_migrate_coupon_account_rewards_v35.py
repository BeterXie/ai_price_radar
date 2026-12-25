from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.migrate_coupon_account_rewards_v35 import migrate
from scripts.migrate_shop_coupons_v16 import migrate_sqlite as migrate_v16_sqlite


def test_v35_migration_is_idempotent_on_sqlite(tmp_path: Path) -> None:
    db_file = tmp_path / "coupons_v35.db"
    migrate_v16_sqlite(str(db_file))
    engine = create_engine(f"sqlite:///{db_file}")
    try:
        migrate(engine)
        migrate(engine)

        with engine.connect() as conn:
            insp = inspect(conn)
            coupon_cols = {c["name"] for c in insp.get_columns("shop_coupons")}
            assert {"reward_type", "usage_note", "allow_lucky_drop"}.issubset(coupon_cols)
            camp_cols = {c["name"] for c in insp.get_columns("coupon_campaigns")}
            assert "reward_type" in camp_cols
            indexes = {idx["name"] for idx in insp.get_indexes("shop_coupons")}
            assert "ix_shop_coupons_reward_drop" in indexes

            long_code = "acct-demo@example.com----SecretPass123456----ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
            assert len(long_code) > 64
            conn.execute(
                text(
                    "INSERT INTO shop_coupons (name, code, discount_amount, min_spend, reward_type, usage_note, allow_lucky_drop, expires_at) "
                    "VALUES (:name, :code, 0, 0, 'account', '格式：账号----密码----2fa', 1, '2028-01-01 00:00:00')"
                ),
                {"name": "OpenAI Plus", "code": long_code},
            )
            saved = conn.execute(
                text("SELECT code, reward_type, usage_note, allow_lucky_drop FROM shop_coupons WHERE code = :code"),
                {"code": long_code},
            ).fetchone()
            assert saved is not None
            assert saved[0] == long_code
            assert saved[1] == "account"
            assert saved[2] == "格式：账号----密码----2fa"
            assert bool(saved[3]) is True
    finally:
        engine.dispose()
