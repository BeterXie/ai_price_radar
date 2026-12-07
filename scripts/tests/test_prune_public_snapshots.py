import json
import os
import time

import pytest

from scripts.prune_public_snapshots import prune


def fixture_files(root):
    now = time.time()
    (root / 'v1' / 'snapshots').mkdir(parents=True)
    (root / 'v1' / 'catalogs').mkdir()
    (root / 'latest.json').write_text(json.dumps({'snapshot_id': 4}))
    (root / 'alerts-latest.json').write_text(json.dumps({'snapshot_id': 3}))
    for kind in ('snapshots', 'catalogs'):
        for identifier in (1, 2, 3, 4):
            path = root / 'v1' / kind / f'{identifier}.json'
            path.write_text(json.dumps({'snapshot_id': identifier}))
            age = 3600 if identifier == 2 else 48 * 3600
            os.utime(path, (now-age, now-age))
    return now


def test_preview_then_prune_preserves_recent_and_all_current_references(tmp_path):
    now = fixture_files(tmp_path)
    preview = prune(tmp_path, now=now)
    assert preview['candidate_files'] == 2 and preview['removed_files'] == 0
    assert preview['protected_snapshot_ids'] == ['3', '4']
    assert (tmp_path / 'v1/snapshots/1.json').exists()
    result = prune(tmp_path, apply=True, now=now)
    assert result['removed_files'] == 2 and result['removed_bytes'] > 0
    for kind in ('snapshots', 'catalogs'):
        assert {p.name for p in (tmp_path / 'v1' / kind).iterdir()} == {'2.json', '3.json', '4.json'}
    assert prune(tmp_path, apply=True, now=now)['removed_files'] == 0


def test_bad_or_missing_current_pointer_prevents_all_deletions(tmp_path):
    fixture_files(tmp_path)
    (tmp_path / 'latest.json').write_text('{bad')
    with pytest.raises(ValueError):
        prune(tmp_path, apply=True)
    assert (tmp_path / 'v1/snapshots/1.json').exists()
    (tmp_path / 'latest.json').write_text('{"snapshot_id":999}')
    with pytest.raises(ValueError, match='missing'):
        prune(tmp_path, apply=True)
    assert (tmp_path / 'v1/catalogs/1.json').exists()


def test_expired_archives_and_orphan_summaries_are_removed_but_temp_files_remain(tmp_path):
    now = fixture_files(tmp_path)
    for name in ('v1/snapshots/5.json.gz', 'v1/catalogs/6.json', 'v1/snapshots/.tmp_7.json'):
        path = tmp_path / name
        path.write_bytes(b'content')
        os.utime(path, (now-48*3600, now-48*3600))
    result = prune(tmp_path, apply=True, now=now)
    assert result['removed_files'] == 4
    assert (tmp_path / 'v1/snapshots/.tmp_7.json').exists()


def test_symlinked_directory_is_rejected_before_any_delete(tmp_path):
    fixture_files(tmp_path)
    original = tmp_path / 'v1/catalogs'
    other = tmp_path / 'other'
    original.rename(other)
    try:
        original.symlink_to(other, target_is_directory=True)
    except OSError:
        pytest.skip('Host does not permit creating directory symlinks')
    with pytest.raises(ValueError, match='symlink'):
        prune(tmp_path, apply=True)
    assert (tmp_path / 'v1/snapshots/1.json').exists()


def test_dangling_alert_pointer_stops_cleanup(tmp_path):
    fixture_files(tmp_path)
    pointer = tmp_path / 'alerts-latest.json'
    pointer.unlink()
    try:
        pointer.symlink_to(tmp_path / 'missing-alerts.json')
    except OSError:
        pytest.skip('Host does not permit creating symlinks')
    with pytest.raises(ValueError, match='symlink'):
        prune(tmp_path, apply=True)
    assert (tmp_path / 'v1/snapshots/1.json').exists()
    assert (tmp_path / 'v1/catalogs/1.json').exists()
