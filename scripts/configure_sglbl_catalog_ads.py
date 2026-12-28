"""Copy the live Sglbl campaign to the all-catalog and two Claude placements.

Dry-run by default. Existing campaigns, copy, links, schedules and switches are
never updated. Run inside the API container with its existing ADMIN_API_KEY.
"""
from __future__ import annotations

import argparse
import json
import os
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

SOURCE_ID = 23
PLACEMENTS = ("catalog_top", "claude_feed", "claude_detail")
COPY_FIELDS = ("title", "description", "sponsor_name", "badge", "cta_text", "link_url", "image_url", "starts_at", "ends_at")


def configure(apply: bool = False, *, opener=urlopen, admin_url="http://127.0.0.1:8000") -> dict:
    key = os.environ.get("ADMIN_API_KEY")
    if not key:
        raise ValueError("ADMIN_API_KEY is required")

    def call(path, payload=None, *, admin=True):
        request = Request(
            admin_url.rstrip("/") + "/api/v1/" + ("admin/" if admin else "") + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Content-Type": "application/json", **({"X-Admin-Key": key} if admin else {})},
        )
        with opener(request, timeout=15) as response:
            return json.load(response)

    slots = call("ads")
    source = next((slot for slot in slots if slot["id"] == SOURCE_ID), None)
    if (not source or source["placement"] != "relay_hub" or source["sponsor_name"] != "SglblAPI"
            or urlsplit(source["link_url"]).hostname != "ai.sglbl.cn"):
        raise ValueError("Expected original SglblAPI campaign 23")
    live_source = call("ads?placement=relay_hub&limit=20", admin=False)
    if not live_source["enabled"] or SOURCE_ID not in {slot["id"] for slot in live_source["items"]}:
        raise ValueError("Source campaign must be live")
    plans = []
    for placement in PLACEMENTS:
        peers = [slot for slot in slots if slot["placement"] == placement]
        matches = [slot for slot in peers if slot["sponsor_name"].casefold() == "sglblapi"
                   or urlsplit(slot["link_url"]).hostname == "ai.sglbl.cn"]
        if len(matches) > 1:
            raise ValueError(f"Duplicate SglblAPI campaigns in {placement}")
        current = matches[0] if matches else None
        live = call(f"ads?placement={placement}&limit=20", admin=False)
        if not live["enabled"]:
            raise ValueError("Advertising is disabled")
        live_ids = {item["id"] for item in live["items"]}
        active_peers = sorted((slot for slot in peers if slot["id"] in live_ids and slot is not current),
                              key=lambda slot: (slot["sort_order"], slot["id"]))
        if placement == "catalog_top" and [slot["sponsor_name"] for slot in active_peers] != ["LLMPort", "DStar"]:
            raise ValueError("Expected LLMPort and DStar before the third catalog card")
        target = {field: source.get(field) for field in COPY_FIELDS}
        target.update(placement=placement, is_enabled=True,
                      sort_order=max((slot["sort_order"] for slot in active_peers), default=20) + 10)
        if current:
            if any(current.get(field) != value for field, value in target.items()) or current["id"] not in live_ids:
                raise ValueError(f"Existing {placement} SglblAPI campaign differs; preserve it for manual review")
        plans.append({"action": "unchanged" if current else "create", "id": current["id"] if current else None, "fields": target})
    # Validate all placements before the first write; reruns complete partial creation.
    if apply:
        for plan in plans:
            if plan["action"] == "create":
                plan["id"] = call("ads", plan["fields"])["id"]
    return {"apply": apply, "source_id": SOURCE_ID, "placements": plans}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(json.dumps(configure(args.apply), ensure_ascii=False))
