"""Early observations from an active LDXP scan. Catalog ownership stays with publication."""
from datetime import datetime, timedelta
from decimal import Decimal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select, text, tuple_, update
from sqlalchemy.orm import Session

from ..models import CollectorJob, Offer, OfferHistory, OfferProbeRequest, Product, RawProduct, Shop
from .classifier import normalize_stock
from .offer_probe import _latest_published_snapshot_id
from .stock_state import as_utc


class InventoryObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shop: str = Field(min_length=1, max_length=128)
    key: str = Field(min_length=1, max_length=300)
    url: str = Field(min_length=1, max_length=2048)
    observed_at: AwareDatetime
    count: int | None = Field(ge=0, le=2_147_483_647, strict=True)
    status: str = Field(max_length=80)
    price: Decimal | None = Field(gt=0, max_digits=12, decimal_places=2)


def apply_inventory(db: Session, job: CollectorJob, observations: list[InventoryObservation], now: datetime) -> int:
    """Only merge newer observations for existing public identities, never infer a deletion."""
    hot = job.kind == "hot_ldxp"
    permitted = set(job.sources[0].get("hot_tokens") or []) if hot else set()
    start = as_utc(job.created_at).replace(microsecond=0)
    newest = {}
    for item in observations:
        if hot and item.shop not in permitted:
            continue
        if not start <= item.observed_at <= now + timedelta(seconds=30):
            continue
        key = (item.shop, item.key)
        if key not in newest or newest[key].observed_at < item.observed_at:
            newest[key] = item
    if not newest:
        return 0

    # Bound lock waits during the final merge of a full publication. Failed
    # checkpoints retry without stalling heartbeat renewal or the full bundle.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SET LOCAL lock_timeout = '2s'"))
    snapshot = _latest_published_snapshot_id(db)
    if snapshot is None:
        return 0
    rows = db.execute(
        select(Offer, Shop.token, RawProduct.source_product_key, RawProduct.source_url)
        .join(Shop, Shop.id == Offer.shop_id)
        .join(RawProduct, RawProduct.id == Offer.raw_product_id)
        .join(Product, Product.id == Offer.product_id)
        .where(
            Offer.snapshot_id == snapshot, Offer.active.is_(True), Offer.approved.is_(True),
            Offer.stock_status != "unavailable", Offer.currency == "CNY",
            Shop.is_visible.is_(True), Shop.platform == "ldxp", Shop.status != "closed",
            Product.is_visible.is_(True), RawProduct.shop_id == Offer.shop_id,
            tuple_(Shop.token, RawProduct.source_product_key).in_(list(newest)),
        )
        .order_by(Offer.id).with_for_update(of=Offer)
    )
    accepted = {}
    for offer, shop, key, url in rows:
        item = newest[(shop, key)]
        if item.url != url or offer.source_url != url or as_utc(offer.observed_at) >= item.observed_at:
            continue
        state = normalize_stock(item.status, item.count)
        if state not in ("in_stock", "out_of_stock"):
            continue
        count = 0 if state == "out_of_stock" else item.count
        price = item.price if item.price is not None else offer.price
        if (state, count, price) != (offer.stock_status, offer.stock_count, offer.price):
            db.add(OfferHistory(offer_id=offer.id, observed_at=item.observed_at, price=price,
                                currency=offer.currency, stock_status=state, stock_count=count))
        offer.stock_status, offer.stock_count, offer.price = state, count, price
        offer.observed_at = item.observed_at
        accepted[offer.id] = item.observed_at
    if accepted:
        # A partial batch may cover only part of a large shop. Acknowledge
        # only the actual requested item after the request was made.
        pending = db.execute(select(OfferProbeRequest.id, OfferProbeRequest.offer_id, OfferProbeRequest.created_at)
                             .where(OfferProbeRequest.platform == "ldxp", OfferProbeRequest.status == "pending",
                                    OfferProbeRequest.offer_id.in_(accepted.keys())))
        completed = [rid for rid, oid, created in pending if as_utc(created) <= accepted[oid]]
        if completed:
            db.execute(update(OfferProbeRequest).where(OfferProbeRequest.id.in_(completed),
                       OfferProbeRequest.status == "pending").values(status="done", finished_at=now, updated_at=now))
        summary = job.result_summary or {}
        job.result_summary = {
            **summary, "inventory_applied": summary.get("inventory_applied", 0) + len(accepted),
            "inventory_received_at": now.isoformat(),
            "inventory_observed_at": max(accepted.values()).isoformat(),
            "inventory_lag_seconds": max(0, int((now - min(accepted.values())).total_seconds())),
        }
    return len(accepted)
