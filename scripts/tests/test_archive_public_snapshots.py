import gzip
import json
import os
import time

import pytest

from scripts import archive_public_snapshots as archive


def test_archive_is_lossless_and_releases_only_the_verified_original(tmp_path):
    path = tmp_path / "42.json"
    content = ('{"quote":"历史报价"}\n' * 120000).encode()
    path.write_bytes(content)
    original_mtime = path.stat().st_mtime_ns
    saved = archive.archive_file(path)
    archived = path.with_suffix(".json.gz")
    assert not path.exists()
    assert gzip.decompress(archived.read_bytes()) == content
    assert saved == len(content) - archived.stat().st_size > 0
    assert archived.stat().st_mtime_ns == original_mtime
    # A previous run may have installed the archive but not unlinked the original.
    path.write_bytes(content)
    assert archive.archive_file(path) == saved
    assert not path.exists()


def test_current_and_recent_snapshots_are_kept(tmp_path):
    directory = tmp_path / "v1" / "snapshots"
    directory.mkdir(parents=True)
    (tmp_path / "latest.json").write_text(json.dumps({"snapshot_id": 3}))
    for snapshot_id in (1, 2, 3):
        (directory / f"{snapshot_id}.json").write_text("{}")
    old = time.time() - 48 * 3600
    for snapshot_id in (1, 3):
        os.utime(directory / f"{snapshot_id}.json", (old, old))
    assert archive.candidates(tmp_path, 24) == [directory / "1.json"]
    (directory / "3.json").unlink()
    with pytest.raises(ValueError, match="Current snapshot"):
        archive.candidates(tmp_path, 24)


def test_different_or_corrupt_archive_never_deletes_original(tmp_path):
    path = tmp_path / "42.json"
    path.write_bytes(b"original" * 1000)
    archived = path.with_suffix(".json.gz")
    archived.write_bytes(gzip.compress(b"different"))
    with pytest.raises(ValueError, match="differs"):
        archive.archive_file(path)
    assert path.read_bytes() == b"original" * 1000
    archived.write_bytes(b"not gzip")
    with pytest.raises(gzip.BadGzipFile):
        archive.archive_file(path)
    assert path.exists()


def test_failed_verification_removes_temporary_file_and_retains_original(tmp_path, monkeypatch):
    path = tmp_path / "42.json"
    path.write_bytes(b"original" * 1000)
    monkeypatch.setattr(archive, "same_bytes", lambda *args: False)
    with pytest.raises(ValueError, match="verification failed"):
        archive.archive_file(path)
    assert list(tmp_path.iterdir()) == [path]


def test_existing_archive_sync_failure_keeps_the_original(tmp_path, monkeypatch):
    path = tmp_path / "42.json"
    content = b"original" * 1000
    path.write_bytes(content)
    path.with_suffix(".json.gz").write_bytes(gzip.compress(content))

    def failed_sync(fd):
        raise OSError("storage sync failed")

    monkeypatch.setattr(archive.os, "fsync", failed_sync)
    with pytest.raises(OSError, match="storage sync failed"):
        archive.archive_file(path)
    assert path.read_bytes() == content
