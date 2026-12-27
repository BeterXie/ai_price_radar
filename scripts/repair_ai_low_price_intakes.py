"""Scoped correction for merchant intakes 1034/1035; preview by default.

Run inside the API container while collector publication is paused. The apply
transaction also takes the publisher's advisory lock, saves a before-state file,
and refuses changed identities, hidden products, or non-public observations.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from sqlalchemy import select, text

from app.database import SessionLocal
from app.models import Offer, Product, RawProduct, Shop, SourceIntake
from app.services.catalog import _base_public_offer_query
from app.services.offer_classification import recompute_offer_metadata_for_slug

NAME = "AI低价源头"
SHOP_URL = "https://www.16688.com.cn/shop/S903282"
GOODS_URL = "https://www.16688.com.cn/goods/G11111916"
TARGETS = (
    (1034, 1802, "ldxp", "aoqrl3yd", "aoqrl3yd", 175261, "dhgwkh", 175260),
    (1035, 1803, "16688", "https://www.16688.store/shop/S903282", "16688-S903282", 175285, "16688:G11111916", 175284),
)


def record(row, fields):
    return {field: getattr(row, field) for field in fields.split()}


def repair(db, *, apply=False, backup_path=None):
    if db.get_bind().dialect.name == "postgresql":
        locked = db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": 0x415052494D504F52})
        if not locked:
            raise ValueError("A catalog publication is running; retry after it finishes")

    def locked_row(model, identity):
        row = db.scalar(select(model).where(model.id == identity).with_for_update())
        if row is None:
            raise ValueError(f"Missing {model.__name__} {identity}")
        return row

    product = db.scalar(select(Product).where(Product.slug == "verification-google", Product.is_visible.is_(True)))
    if product is None:
        raise ValueError("Google / Gemini verification category is not public")
    rows, before = [], []
    for intake_id, shop_id, platform, source_key, token, raw_id, raw_key, offer_id in TARGETS:
        intake = locked_row(SourceIntake, intake_id)
        shop = locked_row(Shop, shop_id)
        raw = locked_row(RawProduct, raw_id)
        offer = locked_row(Offer, offer_id)
        if (intake.source_type != platform or intake.source_key != source_key
                or intake.approved_at is None or intake.status not in {"onboarded", "published", "no_products", "approved"}
                or shop.token != token or shop.platform != platform or not shop.is_visible
                or raw.shop_id != shop_id or raw.source_product_key != raw_key
                or offer.shop_id != shop_id or offer.raw_product_id != raw_id
                or not offer.active or (offer.hidden_reason or "").strip()
                or "manual_unapproved" in (offer.tags or [])):
            raise ValueError(f"Identity or moderation state changed for intake {intake_id}")
        if offer.product is None or offer.product.slug not in {"gemini-account", "verification-google"}:
            raise ValueError(f"Classification changed for offer {offer_id}")
        before.append({
            "intake": record(intake, "id source_type source_key source_url shop_name status product_count failure_reason updated_at"),
            "shop": record(shop, "id token name custom_name source_url updated_at"),
            "raw": record(raw, "id shop_id source_product_key source_url"),
            "offer": record(offer, "id raw_product_id shop_id product_id approved tags classification_confidence delivery_type is_comparable service_period warranty item_fingerprint source_url price stock_count stock_status observed_at snapshot_id updated_at"),
        })
        rows.append((intake, shop, raw, offer))
    excluded = locked_row(Offer, 175283)
    if excluded.shop_id != 1803 or excluded.raw_product_id != 175284 or excluded.approved or not excluded.hidden_reason:
        raise ValueError("The excluded bait product's moderation state changed")
    result = {"apply": apply, "before": before, "target_name": NAME, "target_slug": product.slug,
              "shop_url": SHOP_URL, "goods_url": GOODS_URL, "excluded_offer": excluded.id}
    if apply:
        if backup_path is None:
            raise ValueError("--backup is required for applying the correction")
        fd = os.open(str(backup_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(result, file, ensure_ascii=False, indent=2, default=str)
            file.flush()
            os.fsync(file.fileno())

    for intake, shop, raw, offer in rows:
        intake.shop_name = shop.name = shop.custom_name = NAME
        offer.product_id = product.id
        offer.tags = list(dict.fromkeys([*(offer.tags or []), "manual_override"]))
        offer.classification_confidence = 100
        offer.approved = True
        recompute_offer_metadata_for_slug(offer, product.slug)
        if intake.id == 1035:
            intake.source_url = shop.source_url = SHOP_URL
            raw.source_url = offer.source_url = GOODS_URL
    db.flush()
    visible = db.scalars(_base_public_offer_query(db, include_details=False).where(Offer.shop_id.in_([1802, 1803]))).all()
    if not {175260, 175284}.issubset({offer.id for offer in visible}):
        raise ValueError("A corrected offer is not public in the current snapshot; transaction must roll back")
    for intake, shop, _, _ in rows:
        intake.product_count = sum(offer.shop_id == shop.id for offer in visible)
        intake.status = "published"
        intake.failure_reason = ""
    result["public_counts"] = {intake.id: intake.product_count for intake, *_ in rows}
    if apply:
        db.commit()
    else:
        db.rollback()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    with SessionLocal() as db:
        result = repair(db, apply=args.apply, backup_path=args.backup)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
