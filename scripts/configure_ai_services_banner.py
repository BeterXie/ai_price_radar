"""Append the AI services image banner after the updated Web and API are deployed.

Dry run by default. Retains existing banners, their order and the master switch.
Reads the existing API container's ADMIN_API_KEY without printing it.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "homepage-ai-services-banner.json"


def configure(target: dict, apply=False, opener=urlopen, api_url="http://127.0.0.1:8000") -> dict:
    key = os.environ.get("ADMIN_API_KEY", "")
    if not key:
        raise ValueError("Use the existing API container's ADMIN_API_KEY")
    if (target.get("link_url") != "/relays" or target.get("image_url") != "/banners/ai-services.webp"
            or target.get("content_type") != "recommendation" or not target.get("image_only")
            or target.get("content_id") is not None or not target.get("is_enabled")):
        raise ValueError("Expected the approved AI services image banner")

    def call(admin=True, payload=None):
        request = Request(
            api_url.rstrip("/") + "/api/v1/" + ("admin/" if admin else "") + "home-banners",
            data=None if payload is None else json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", **({"X-Admin-Key": key} if admin else {})},
        )
        with opener(request, timeout=20) as response:
            return json.load(response)

    current = call()
    existing = [row for row in current["items"] if row["content_type"] == "recommendation" and row["link_url"] == "/relays"]
    if len(existing) > 1 or (existing and any(existing[0].get(k) != v for k, v in target.items())):
        raise ValueError("An existing AI services banner differs; review it before writing")
    result = {"apply": apply, "changed": not existing, "enabled": current["enabled"], "item": target}
    if not apply:
        return result
    saved = existing[0] if existing else call(payload=target)
    verified = call()
    before_other = [row for row in current["items"] if row["id"] != saved["id"]]
    after_other = [row for row in verified["items"] if row["id"] != saved["id"]]
    # Click counters may advance during configuration; compare only settings and content.
    unchanged = lambda rows: [{k: v for k, v in row.items() if k != "click_count"} for row in rows]
    if (unchanged(before_other) != unchanged(after_other)
            or any(verified[k] != current[k] for k in ("enabled", "autoplay"))
            or any(saved.get(k) != v for k, v in target.items())):
        raise RuntimeError("Banner verification failed; inspect configuration before continuing")
    if current["enabled"]:
        public = call(admin=False)
        visible = next((item for item in public["items"] if item["id"] == saved["id"]), None)
        if not visible or any(visible.get(k) != target[k] for k in ("link_url", "image_url", "image_only", "navigation_mode")):
            raise RuntimeError("The added banner is not publicly visible; inspect the API version and configuration")
    return {**result, "id": saved["id"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(json.dumps(configure(json.loads(args.config.read_text(encoding="utf-8")), args.apply), ensure_ascii=False, indent=2))
