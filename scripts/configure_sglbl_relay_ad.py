"""Idempotently install the user-approved SglblAPI relay sponsorship.

Run after deploying web, inside the healthy API container. Requires its existing
ADMIN_API_KEY. Default prints the planned action without writing anything.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / "config" / "sglbl-relay.json"
RELAY_ID = 34
RELAY_RANK = 4
AD_RANK = 5
FIELDS = (
    "placement",
    "sponsor_name",
    "title",
    "description",
    "cta_text",
    "link_url",
    "image_url",
    "badge",
    "sort_order",
    "is_enabled",
)


def configure(config: dict, apply: bool, opener=urlopen, admin_url="http://127.0.0.1:8000") -> dict:
    key = os.environ.get("ADMIN_API_KEY", "")
    if not key:
        raise ValueError("ADMIN_API_KEY must be set by the existing API container")

    def call(path: str, payload: dict | None = None, method: str | None = None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(
            admin_url.rstrip("/") + "/api/v1/admin/" + path,
            data=data,
            headers={"X-Admin-Key": key, "Content-Type": "application/json"},
            method=method or ("GET" if payload is None else "POST"),
        )
        with opener(request, timeout=15) as response:
            return json.load(response)

    destination = urlsplit(config["link_url"])
    domain = destination.hostname
    if (destination.scheme != "https" or destination.netloc != "ai.sglbl.cn" or destination.path != "/sign-up"
            or not parse_qs(destination.query).get("aff") or config["placement"] != "relay_hub"
            or config["sponsor_name"] != "SglblAPI" or not config["is_enabled"]):
        raise ValueError("Expected the reviewed SglblAPI relay campaign")
    slots = call("ads?placement=relay_hub")
    matches = [
        slot for slot in slots
        if slot.get("placement") == "relay_hub"
        and (
            (slot.get("sponsor_name") or "").casefold() == "sglblapi"
            or urlsplit(slot.get("link_url", "")).hostname == domain
        )
    ]
    if len(matches) > 1:
        raise ValueError("Duplicate SglblAPI relay sponsorships need manual reconciliation")

    target = {field: config[field] for field in FIELDS}
    current = matches[0] if matches else None
    if current and (current["sponsor_name"] != config["sponsor_name"] or current["link_url"] != target["link_url"]):
        raise ValueError("Conflicting SglblAPI ad identity")
    # The two catalogues are independent. Check the live campaign order, including schedules.
    with opener(Request(admin_url.rstrip("/") + "/api/v1/ads?placement=relay_hub&limit=6"), timeout=15) as response:
        live = json.load(response)
    live_ids = {item["id"] for item in live["items"]}
    peers = sorted((s for s in slots if s["id"] in live_ids and s is not current),
                   key=lambda s: (s["sort_order"], s["id"]))
    if (len(peers) != AD_RANK or [s["sponsor_name"] for s in peers[-2:]] != ["DStar", "LLMPort"]
            or not peers[-2]["sort_order"] < target["sort_order"] < peers[-1]["sort_order"]):
        raise ValueError("Expected the fifth ad between DStar and LLMPort")
    if current and current["id"] not in live_ids and (current.get("starts_at") or current.get("ends_at")):
        raise ValueError("Existing SglblAPI campaign has an inactive schedule")

    relays = call("relays")
    relay_matches = [
        r for r in relays if r["id"] == RELAY_ID or urlsplit(r["url"]).hostname == domain
    ]
    if len(relay_matches) != 1:
        raise ValueError("Expected exactly one SglblAPI relay station")
    station = relay_matches[0]
    if (station["id"] != RELAY_ID or station["name"] != config["sponsor_name"]
            or urlsplit(station["url"]).hostname != domain
            or not station["is_enabled"] or station["review_status"] != "approved"):
        raise ValueError("SglblAPI station must match the approved, live directory entry")
    # The directory groups sponsors first, then orders by (sort_order, id).
    # Enabling the badge alone places station 34 after the other two tied at 100.
    sponsored = sorted(
        (r["sort_order"], r["id"]) for r in relays
        if r["is_enabled"] and r["review_status"] == "approved" and (r["is_sponsored"] or r["id"] == RELAY_ID)
    )
    if sponsored.index((station["sort_order"], RELAY_ID)) + 1 != RELAY_RANK:
        raise ValueError("Enabling sponsorship would not put SglblAPI fourth in the directory")

    if station["url"] not in ("https://ai.sglbl.cn/", "https://ai.sglbl.cn", target["link_url"]):
        raise ValueError("Unexpected SglblAPI directory destination, check its referral before updating")
    relay_patch = {}
    if station["url"] != target["link_url"]:
        relay_patch["url"] = target["link_url"]
    if not station["is_sponsored"]:
        relay_patch["is_sponsored"] = True
    changed = current is None or any(current.get(field) != value for field, value in target.items())
    action = "create" if current is None else "update" if changed else "unchanged"
    if apply and changed:
        current = call("ads" if current is None else f"ads/{current['id']}", target, "POST" if current is None else "PATCH")
    if apply and relay_patch:
        call(f"relays/{RELAY_ID}", relay_patch, "PATCH")
    return {
        "ad_action": action,
        "ad_id": current.get("id") if current else None,
        "ad_rank": AD_RANK,
        "ad_sort_order": target["sort_order"],
        "relay_action": "update" if relay_patch else "unchanged",
        "relay_id": RELAY_ID,
        "relay_rank": RELAY_RANK,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--apply", action="store_true", help="configure the ad and enable the directory sponsorship")
    args = parser.parse_args()
    with args.config.open(encoding="utf-8") as source:
        result = configure(json.load(source), args.apply)
    print(json.dumps({**result, "apply": args.apply}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
