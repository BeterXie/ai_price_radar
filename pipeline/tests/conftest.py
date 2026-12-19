from __future__ import annotations

import pytest

import export_snapshot


@pytest.fixture(autouse=True)
def isolate_public_snapshot_output(tmp_path, monkeypatch):
    """Prevent separate SQLite tests with reused snapshot IDs sharing feed files."""
    monkeypatch.setattr(export_snapshot, "DEFAULT_OUTPUT_DIR", tmp_path / "public-data")
