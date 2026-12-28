import copy
import io
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from scripts.configure_sglbl_catalog_ads import configure


@pytest.fixture
def campaigns(monkeypatch):
    monkeypatch.setenv("ADMIN_API_KEY", "test-only")
    source = {"id": 23, "placement": "relay_hub", "sponsor_name": "SglblAPI", "title": "原话术",
              "description": "原说明", "badge": "赞助", "cta_text": "冲冲冲！", "image_url": "/sponsors/sglbl.svg",
              "link_url": "https://ai.sglbl.cn/sign-up?utm_source=pricememo&aff=KbdL",
              "is_enabled": True, "sort_order": 27, "starts_at": None, "ends_at": None}
    slots = [source]
    for id_, name in [(1, "LLMPort"), (22, "DStar")]:
        slots.append({**source, "id": id_, "placement": "catalog_top", "sponsor_name": name,
                      "sort_order": 10 if id_ == 1 else 20, "link_url": f"https://{name.lower()}.example.com/?aff=original"})
    slots.append({**source, "id": 4, "placement": "claude_feed", "sponsor_name": "Sidrune AI",
                  "link_url": "https://sidrune.example.com", "is_enabled": False})
    writes = []
    def opener(request, **kwargs):
        url = urlsplit(request.full_url)
        if request.get_method() == "POST":
            item = {**json.loads(request.data), "id": max(s["id"] for s in slots) + 1}
            slots.append(item)
            writes.append(item)
            data = item
        elif "/admin/" in url.path:
            data = slots
        else:
            placement = parse_qs(url.query)["placement"][0]
            data = {"enabled": True, "items": [s for s in slots if s["is_enabled"] and s["placement"] == placement]}
        return io.BytesIO(json.dumps(data).encode())
    return slots, writes, opener


def test_preview_apply_and_repeat_preserve_existing_campaigns(campaigns):
    slots, writes, opener = campaigns
    before = copy.deepcopy(slots)
    preview = configure(opener=opener)
    assert not writes and slots == before
    assert len(preview["placements"]) == 3
    result = configure(True, opener=opener)
    assert len(writes) == 3
    assert slots[:len(before)] == before
    assert result["placements"][0]["fields"]["sort_order"] == 30
    for slot in writes:
        for field in ("title", "description", "link_url", "cta_text", "image_url", "starts_at", "ends_at"):
            assert slot[field] == before[0][field]
    assert {plan["action"] for plan in configure(True, opener=opener)["placements"]} == {"unchanged"}
    assert len(writes) == 3


def test_conflict_stops_all_writes(campaigns):
    slots, writes, opener = campaigns
    slots.append({**slots[0], "id": 40, "placement": "claude_detail", "title": "运营已修改"})
    with pytest.raises(ValueError, match="differs"):
        configure(True, opener=opener)
    assert not writes


def test_unexpected_catalog_order_stops_before_writes(campaigns):
    slots, writes, opener = campaigns
    slots[1]["sort_order"] = 50
    with pytest.raises(ValueError, match="Expected LLMPort"):
        configure(True, opener=opener)
    assert not writes
