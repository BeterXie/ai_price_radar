"""Build the same classification inputs for admin repair and repair previews."""
from __future__ import annotations

from .classifier import Classification, classify_product, resolve_offer_metadata_for_slug


def extract_offer_classification_inputs(offer) -> tuple[str, str, str, str]:
    raw = offer.raw_product
    source_platform = str(getattr(offer.shop, "platform", "") or "")
    raw_json = raw.raw_json if isinstance(raw.raw_json, dict) else {}
    categories = [raw.original_category]
    descriptions = [raw_json.get("description", "")]
    if source_platform.strip().casefold() == "16688":
        category = raw_json.get("sourceCategory") or raw_json.get("source_category")
        categories.append(category.get("name", "") if isinstance(category, dict) else category)
        descriptions.extend(raw_json.get(key, "") for key in ("content", "instruction", "remark"))
    return (
        raw.original_name or "",
        " ".join(str(value or "") for value in categories),
        " ".join(str(value or "") for value in descriptions),
        source_platform,
    )


def classify_offer(offer) -> Classification:
    title, category, description, source_platform = extract_offer_classification_inputs(offer)
    return classify_product(
        title,
        category,
        description,
        source_platform=source_platform,
        price=offer.price,
        currency=getattr(offer, "currency", None) or "CNY",
    )


def recompute_offer_metadata_for_slug(
    offer,
    slug: str | None,
    *,
    delivery_type_override: str | None = None,
) -> None:
    if offer.raw_product is None:
        return
    title, category, description, _ = extract_offer_classification_inputs(offer)
    delivery_type, is_comparable, period, warranty, fingerprint = resolve_offer_metadata_for_slug(
        title,
        category,
        description,
        slug=slug,
        delivery_type_override=delivery_type_override,
    )
    offer.delivery_type = delivery_type
    offer.is_comparable = is_comparable
    offer.service_period = period
    offer.warranty = warranty
    offer.item_fingerprint = fingerprint
