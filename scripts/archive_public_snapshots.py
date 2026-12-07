"""Losslessly archive historical public snapshots; Python 3.6+ on the host.

Deploy the API's gzip-storage reader first. The current snapshot, latest.json,
catalog summaries and alert reports are never changed. Run with the existing
refresh lock so publishing cannot race with the current-snapshot exclusion.
"""
import argparse
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time

CHUNK_BYTES = 1024 * 1024


def same_bytes(plain, compressed):
    with plain.open('rb') as original, gzip.open(str(compressed), 'rb') as archived:
        while True:
            chunk = original.read(CHUNK_BYTES)
            if archived.read(len(chunk) or 1) != chunk:
                return False
            if not chunk:
                return True


def identity(path):
    info = path.stat()
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def archive_file(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('Only regular snapshot files may be archived: ' + str(path))
    before = identity(path)
    info = path.stat()
    archive = path.with_suffix('.json.gz')
    temporary = None
    try:
        if archive.exists() or archive.is_symlink():
            if archive.is_symlink() or not archive.is_file() or not same_bytes(path, archive):
                raise ValueError('Existing archive differs from original: ' + str(archive))
        else:
            with tempfile.NamedTemporaryFile(prefix='.' + path.name + '.', suffix='.tmp', dir=str(path.parent), delete=False) as target:
                temporary = Path(target.name)
                with path.open('rb') as original, gzip.GzipFile(filename='', mode='wb', fileobj=target, compresslevel=6, mtime=int(info.st_mtime)) as compressed:
                    shutil.copyfileobj(original, compressed, CHUNK_BYTES)
                target.flush()
                os.fsync(target.fileno())
            if not same_bytes(path, temporary):
                raise ValueError('Archive verification failed: ' + str(path))
            if identity(path) != before:
                raise ValueError('Snapshot changed while archiving: ' + str(path))
            if temporary.stat().st_size >= info.st_size:
                return 0
            if hasattr(os, 'chown'):
                os.chown(str(temporary), info.st_uid, info.st_gid)
            os.chmod(str(temporary), stat.S_IMODE(info.st_mode))
            os.utime(str(temporary), ns=(info.st_atime_ns, info.st_mtime_ns))
            temporary.replace(archive)
            temporary = None
        if identity(path) != before:
            raise ValueError('Snapshot changed before removal: ' + str(path))
        # Persist the verified archive before removing the original pathname.
        # This also covers archives installed by an earlier interrupted run.
        with archive.open('r+b') as persisted:
            os.fsync(persisted.fileno())
        if hasattr(os, 'O_DIRECTORY'):
            directory_fd = os.open(str(path.parent), os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        path.unlink()
        return info.st_size - archive.stat().st_size
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def candidates(data_dir, older_than_hours):
    root = data_dir.resolve(strict=True)
    directory = root / 'v1' / 'snapshots'
    if directory.resolve(strict=True) != directory or not directory.is_dir():
        raise ValueError('Snapshot directory must not be a symlink')
    with (root / 'latest.json').open('r', encoding='utf-8') as stream:
        current_id = str(json.load(stream)['snapshot_id'])
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', current_id):
        raise ValueError('Invalid latest snapshot ID')
    if not (directory / (current_id + '.json')).is_file():
        raise ValueError('Current snapshot must remain available as plain JSON')
    cutoff = time.time() - older_than_hours * 3600
    return [path for path in sorted(directory.glob('*.json'))
            if re.fullmatch(r'[A-Za-z0-9_-]{1,128}\.json', path.name)
            and path.stem != current_id and not path.is_symlink()
            and path.is_file() and path.stat().st_mtime < cutoff]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--older-than-hours', type=float, default=24)
    parser.add_argument('--limit', type=int, default=None)
    parser.add_argument('--lock-file', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if args.older_than_hours < 1 or (args.limit is not None and args.limit < 1):
        parser.error('Keep at least one hour; limit must be positive')
    if args.apply and args.lock_file is None:
        parser.error('--apply requires the production refresh --lock-file')

    def run():
        paths = candidates(args.data_dir, args.older_than_hours)[:args.limit]
        print(json.dumps({'candidates': len(paths), 'original_bytes': sum(path.stat().st_size for path in paths), 'apply': args.apply}), flush=True)
        if not args.apply:
            return
        freed = 0
        for index, path in enumerate(paths, 1):
            freed += archive_file(path)
            if index % 25 == 0 or index == len(paths):
                print(json.dumps({'processed': index, 'total': len(paths), 'freed_bytes': freed}), flush=True)

    if args.apply:
        import fcntl
        with args.lock_file.open('a') as lock:
            deadline = time.monotonic() + 900
            while True:
                try:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError('Refresh lock was busy for 15 minutes')
                    time.sleep(5)
            run()
    else:
        run()


if __name__ == '__main__':
    main()
