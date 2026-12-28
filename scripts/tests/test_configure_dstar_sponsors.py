import json
from copy import deepcopy
from io import BytesIO

import pytest

from scripts.configure_dstar_sponsors import DEFAULT_CONFIG, configure


@pytest.fixture
def logo_patch(monkeypatch):
    monkeypatch.setenv("ADMIN_API_KEY", "local-test-key")
    return json.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))


class Campaigns:
    def __init__(self):
        self.rows = [
            dict(id=16, sponsor_name="DStar", placement="home_hero", title="Home headline",
                 description="Original home description", cta_text="Register", image_url="/old-home.png",
                 link_url="https://cn.dstar.fyi/register?aff=home", is_enabled=True,
                 sort_order=20, starts_at=None, ends_at=None),
            dict(id=17, sponsor_name="DStar", placement="relay_hub", title="Relay headline",
                 description="Original relay description", cta_text="Get API access", image_url="/old-relay.png",
                 link_url="https://dstar.fyi/register?aff=relay", is_enabled=False,
                 sort_order=25, starts_at="2026-12-01T00:00:00", ends_at="2027-01-01T00:00:00"),
        ]
        self.writes = []
        self.overwrite_copy = False

    def __call__(self, request, timeout):
        assert timeout == 20
        assert request.get_header("X-admin-key") == "local-test-key"
        if request.method == "GET":
            return BytesIO(json.dumps(self.rows).encode())
        assert request.method == "PATCH"
        row_id = int(request.full_url.rsplit("/", 1)[1])
        patch = json.loads(request.data)
        self.writes.append((row_id, patch))
        row = next(row for row in self.rows if row["id"] == row_id)
        row.update(patch)
        if self.overwrite_copy:
            row["title"] = "Unexpected replacement"
        return BytesIO(json.dumps(row).encode())


def test_preview_leaves_existing_campaigns_untouched(logo_patch):
    campaigns = Campaigns()
    original = deepcopy(campaigns.rows)
    plan = configure(logo_patch, opener=campaigns)
    assert plan["patch"] == {"image_url": "/sponsors/dstar-flat.png"}
    assert campaigns.rows == original and not campaigns.writes


def test_logo_refresh_preserves_distinct_copy_and_campaign_settings(logo_patch):
    campaigns = Campaigns()
    original = deepcopy(campaigns.rows)
    configure(logo_patch, apply=True, opener=campaigns)
    assert campaigns.rows == [{**row, "image_url": "/sponsors/dstar-flat.png"} for row in original]
    assert campaigns.writes == [(16, logo_patch), (17, logo_patch)]
    configure(logo_patch, apply=True, opener=campaigns)
    assert len(campaigns.writes) == 2


@pytest.mark.parametrize("field", ["title", "description", "cta_text"])
def test_copy_changes_are_rejected_before_any_write(logo_patch, field):
    campaigns = Campaigns()
    with pytest.raises(ValueError, match="preserve the sponsor's copy"):
        configure({**logo_patch, field: "Replacement"}, apply=True, opener=campaigns)
    assert not campaigns.writes


def test_unexpected_server_copy_change_stops_the_rollout(logo_patch):
    campaigns = Campaigns()
    campaigns.overwrite_copy = True
    with pytest.raises(RuntimeError, match="verification failed"):
        configure(logo_patch, apply=True, opener=campaigns)
    assert len(campaigns.writes) == 1
