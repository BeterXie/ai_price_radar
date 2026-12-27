"""Configure the three approved homepage banners after deploying v3.9.181.

Uses existing API-container credentials; dry run by default. Unknown existing
banners abort before writing. Partial runs can be resumed without duplicating
items. A failed write keeps the master switch off until the configuration is fixed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "homepage-banner-launch.json"


def configure(config: dict, apply: bool = False, opener=urlopen, api_url="http://127.0.0.1:8000") -> dict:
    key = os.environ.get("ADMIN_API_KEY", "")
    if not key:
        raise ValueError("Use the existing API container's ADMIN_API_KEY")

    def call(path, payload=None, method=None, admin=True):
        request = Request(
            api_url.rstrip("/") + "/api/v1/" + ("admin/" if admin else "") + path,
            data=None if payload is None else json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", **({"X-Admin-Key": key} if admin else {})},
            method=method or ("GET" if payload is None else "POST"),
        )
        with opener(request, timeout=20) as response:
            return json.load(response)

    current = call("home-banners")
    ads_enabled = call("settings")["ad_slots_enabled"]
    ads = call("ads?placement=relay_hub")
    sponsors = [ad for ad in ads if ad["id"] == config["sponsor_ad_id"]]
    if len(sponsors) != 1:
        raise ValueError("The approved production sponsor ad is missing")
    sponsor = sponsors[0]
    sponsor_url = urlsplit(sponsor["link_url"])
    if (sponsor["sponsor_name"] != config["sponsor_name"] or not sponsor["is_enabled"]
            or sponsor_url.scheme != "https" or sponsor_url.hostname != config["sponsor_domain"]):
        raise ValueError("The existing sponsor identity or destination changed")

    targets = []
    for entry in config["items"]:
        target = {
            "description": "", "image_url": "", "mobile_image_url": "", "logo_url": "", "image_alt": "",
            "video_url": "", "video_autoplay": True, "image_only": False, "content_id": None,
            "published_at": None, "starts_at": None, "ends_at": None, "link_url": "", "is_enabled": True,
            **{k: v for k, v in entry.items() if k != "content_slug"},
        }
        if entry.get("content_slug"):
            slug = entry["content_slug"]
            article = call("skills/" + quote(slug, safe=""), admin=False)
            if article["slug"] != slug or not article["is_visible"]:
                raise ValueError("A selected article is no longer public")
            published = datetime.fromisoformat(article["created_at"])
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
            target.update(content_id=article["id"], link_url="/skills/" + quote(slug, safe=""),
                          published_at=published.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"))
            if target["video_url"] and not all(url in article["content_markdown"] for url in (target["video_url"], target["image_url"])):
                raise ValueError("The video's article no longer references the approved media")
        else:
            if target["content_type"] != "sponsor" or target["sponsor_name"] != config["sponsor_name"]:
                raise ValueError("Expected the approved sponsor in the second slide")
            # Preserve all production affiliate parameters verbatim.
            target["link_url"] = sponsor["link_url"]
        targets.append(target)
    if len(targets) != 3 or [t["content_type"] for t in targets] != ["news", "sponsor", "news"]:
        raise ValueError("Expected video, sponsor, then article")

    def identity(item):
        return ("sponsor", item["sponsor_name"]) if item["content_type"] == "sponsor" else ("content", item["content_id"])

    expected = {identity(item) for item in targets}
    existing = {identity(item): item for item in current["items"]}
    if len(expected) != 3 or len(existing) != len(current["items"]) or set(existing) - expected:
        raise ValueError("Unexpected or duplicate existing banners; reconcile before applying")
    changed = any(identity(t) not in existing or any(existing[identity(t)].get(k) != v for k, v in t.items()) for t in targets)
    order_changed = [identity(item) for item in current["items"]] != [identity(item) for item in targets]
    plan = {"apply": apply, "changed": changed or order_changed or not current["enabled"] or not current["autoplay"], "ads_enabled": ads_enabled, "items": targets}
    if not apply or not plan["changed"]:
        return plan

    call("home-banners/settings", {"enabled": False}, "PATCH")
    # Save every item as a draft first so a partial run never fills the 3-item limit.
    for item in current["items"]:
        if item["is_enabled"]:
            call(f"home-banners/{item['id']}", {"is_enabled": False}, "PATCH")
    ids = []
    for target in targets:
        old = existing.get(identity(target))
        saved = call("home-banners" if old is None else f"home-banners/{old['id']}",
                     {**target, "is_enabled": False}, "POST" if old is None else "PUT")
        ids.append(saved["id"])
    call("home-banners/order", {"ids": ids})
    for slot_id in ids:
        call(f"home-banners/{slot_id}", {"is_enabled": True}, "PATCH")
    try:
        call("home-banners/settings", {"enabled": True, "autoplay": True}, "PATCH")
        saved = call("home-banners")
        if ([item["id"] for item in saved["items"]] != ids
                or any(any(row.get(k) != v for k, v in target.items()) for row, target in zip(saved["items"], targets))):
            raise RuntimeError("The saved banners do not match the approved configuration")
        live = call("home-banners", admin=False)
        visible_ids = [slot_id for slot_id, target in zip(ids, targets) if ads_enabled or target["content_type"] != "sponsor"]
        if [item["id"] for item in live["items"]] != visible_ids:
            raise RuntimeError("The public banners do not match the approved visible order")
    except Exception:
        try:
            call("home-banners/settings", {"enabled": False}, "PATCH")
        except Exception as close_error:
            raise RuntimeError("Launch verification failed and the master switch could not be closed; check it manually") from close_error
        raise
    return {**plan, "ids": ids}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(json.dumps(configure(json.loads(args.config.read_text(encoding="utf-8")), args.apply), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
