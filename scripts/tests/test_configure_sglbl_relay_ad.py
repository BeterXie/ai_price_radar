import json
from io import BytesIO
from urllib.parse import urlsplit

import pytest

from scripts.configure_sglbl_relay_ad import DEFAULT_CONFIG, configure


@pytest.fixture
def campaign(monkeypatch):
    monkeypatch.setenv("ADMIN_API_KEY", "local-test-key")
    return json.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))


class Catalog:
    def __init__(self):
        self.ads = [
            dict(id=i, placement="relay_hub", sponsor_name=name, sort_order=order, link_url="https://example.org/")
            for i, name, order in [(3, "Sidrune AI", 0), (7, "auto-code", 10), (9, "电子猫", 20),
                                   (17, "DStar", 25), (10, "LLMPort", 30)]
        ]
        self.relays = [
            dict(id=i, name=name, sort_order=order, is_sponsored=i != 34, review_status="approved",
                 is_enabled=True, url="https://ai.sglbl.cn/" if i == 34 else "https://example.org/")
            for i, name, order in [(11, "auto-code", 1), (1, "LLMPort", 100), (6, "电子猫", 100),
                                   (26, "DStar", 101), (34, "SglblAPI", 100)]
        ]
        self.writes = []

    def __call__(self, request, timeout):
        path = request.full_url.removeprefix("http://127.0.0.1:8000/api/v1/")
        assert timeout == 15
        if path == "ads?placement=relay_hub&limit=6":
            assert request.get_header("X-admin-key") is None
            return BytesIO(json.dumps({"enabled": True, "items": self.ads}).encode())
        assert request.get_header("X-admin-key") == "local-test-key"
        if request.method == "GET":
            assert path in ("admin/relays", "admin/ads?placement=relay_hub")
            return BytesIO(json.dumps(self.relays if path == "admin/relays" else self.ads).encode())
        data = json.loads(request.data)
        self.writes.append((request.method, path, data))
        if path == "admin/ads":
            saved = {**data, "id": 71}
            self.ads.append(saved)
        else:
            saved = self.relays[-1] if path == "admin/relays/34" else self.ads[-1]
            saved.update(data)
        return BytesIO(json.dumps(saved).encode())


def test_preview_is_read_only_and_checks_both_orders(campaign):
    catalog = Catalog()
    plan = configure(campaign, False, catalog)
    assert (plan["ad_rank"], plan["relay_rank"]) == (5, 4)
    assert (plan["ad_action"], plan["relay_action"]) == ("create", "update")
    assert not catalog.writes


def test_fifth_ad_is_independent_of_fourth_pelican_station_and_safe_to_repeat(campaign):
    catalog = Catalog()
    result = configure(campaign, True, catalog)
    assert result["ad_id"] == 71 and result["relay_id"] == 34
    assert urlsplit(campaign["link_url"]).query == "utm_source=pricememo&aff=KbdL"
    assert catalog.writes == [
        ("POST", "admin/ads", campaign),
        ("PATCH", "admin/relays/34", {"is_sponsored": True, "url": campaign["link_url"]}),
    ]
    assert [a["id"] for a in sorted(catalog.ads, key=lambda a: a["sort_order"])] == [3, 7, 9, 17, 71, 10]
    assert [r["id"] for r in sorted(catalog.relays, key=lambda r: (not r["is_sponsored"], r["sort_order"], r["id"]))] == [11, 1, 6, 34, 26]
    again = configure(campaign, True, catalog)
    assert again["ad_action"] == again["relay_action"] == "unchanged"
    assert len(catalog.writes) == 2


def test_patch_only_existing_owned_campaign(campaign):
    catalog = Catalog()
    catalog.ads.append({**campaign, "id": 71, "sort_order": 24})
    catalog.relays[-1]["is_sponsored"] = True
    catalog.relays[-1]["url"] = campaign["link_url"]
    configure(campaign, True, catalog)
    assert catalog.writes == [("PATCH", "admin/ads/71", campaign)]


def test_active_station_gets_only_missing_invitation(campaign):
    catalog = Catalog()
    catalog.ads.append({**campaign, "id": 23})
    catalog.relays[-1]["is_sponsored"] = True
    assert configure(campaign, False, catalog)["relay_action"] == "update"
    assert not catalog.writes
    configure(campaign, True, catalog)
    assert catalog.writes == [("PATCH", "admin/relays/34", {"url": campaign["link_url"]})]
    assert configure(campaign, True, catalog)["relay_action"] == "unchanged"
    assert len(catalog.writes) == 1


@pytest.mark.parametrize("invalid", [
    "duplicate ad", "domain conflict", "duplicate station", "missing station", "different station",
    "disabled station", "unapproved station", "ad rank", "station rank", "other referral", "missing referral",
    "changed campaign referral",
])
def test_preflight_stops_before_any_write(campaign, invalid):
    catalog = Catalog()
    station = catalog.relays[-1]
    if invalid == "changed campaign referral":
        catalog.ads.append({**campaign, "id": 23, "link_url": "https://ai.sglbl.cn/sign-up?aff=other"})
    elif invalid == "other referral":
        station["url"] = "https://ai.sglbl.cn/sign-up?aff=different"
    elif invalid == "missing referral":
        campaign["link_url"] = "https://ai.sglbl.cn/sign-up"
    elif invalid == "duplicate ad":
        catalog.ads.extend([{**campaign, "id": 71}, {**campaign, "id": 72}])
    elif invalid == "domain conflict":
        catalog.ads.append({**campaign, "id": 71, "link_url": "https://example.org/"})
    elif invalid == "duplicate station":
        catalog.relays.append({**station, "id": 35})
    elif invalid == "missing station":
        catalog.relays.pop()
    elif invalid == "different station":
        station["url"] = "https://example.org/"
    elif invalid == "disabled station":
        station["is_enabled"] = False
    elif invalid == "unapproved station":
        station["review_status"] = "pending"
    elif invalid == "ad rank":
        catalog.ads[3]["sort_order"] = 28
    elif invalid == "station rank":
        station["sort_order"] = 102
    with pytest.raises(ValueError):
        configure(campaign, True, catalog)
    assert not catalog.writes
