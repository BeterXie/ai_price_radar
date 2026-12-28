"""Refresh DStar's logo while preserving each placement's existing copy. Dry run by default."""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "dstar-sponsor-refresh.json"


def configure(patch, apply=False, opener=urlopen, api_url="http://127.0.0.1:8000"):
    key = os.environ.get("ADMIN_API_KEY", "")
    if not key or set(patch) != {"image_url"}:
        raise ValueError("Use existing admin credentials and an image-only patch; preserve the sponsor's copy")

    def call(path, payload=None):
        request = Request(api_url.rstrip("/") + "/api/v1/admin/" + path,
                          data=None if payload is None else json.dumps(payload).encode("utf-8"),
                          headers={"X-Admin-Key": key, "Content-Type": "application/json"},
                          method="GET" if payload is None else "PATCH")
        with opener(request, timeout=20) as response:
            return json.load(response)

    rows = [row for row in call("ads") if row["sponsor_name"].strip().lower() == "dstar"]
    if not rows or any(urlsplit(row["link_url"]).hostname not in ("dstar.fyi", "cn.dstar.fyi") for row in rows):
        raise ValueError("DStar campaign identity or domain changed; inspect before writing")
    plan = {"apply": apply, "patch": patch, "placements": [{"id": row["id"], "placement": row["placement"], "link_url": row["link_url"]} for row in rows]}
    if apply:
        for row in rows:
            if all(row[k] == v for k, v in patch.items()):
                continue
            saved = call(f"ads/{row['id']}", patch)
            if (any(saved[k] != v for k, v in patch.items())
                    or any(saved[k] != row[k] for k in ("title", "description", "cta_text", "placement", "link_url", "is_enabled", "sort_order", "starts_at", "ends_at"))):
                raise RuntimeError("DStar campaign verification failed")
    return plan


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    print(json.dumps(configure(json.loads(args.config.read_text(encoding="utf-8")), args.apply), ensure_ascii=False, indent=2))
