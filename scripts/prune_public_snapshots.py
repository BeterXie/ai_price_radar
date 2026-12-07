"""Keep 24 hours of public snapshots and summaries, plus all current pointers."""
import argparse
import json
from pathlib import Path
import re
import time

RETENTION_SECONDS = 24 * 60 * 60
VALID_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')


def current_ids(root):
    result = set()
    for name in ('latest.json', 'alerts-latest.json'):
        pointer = root / name
        if pointer.is_symlink():
            raise ValueError('Pointer must not be a symlink')
        if name == 'alerts-latest.json' and not pointer.exists():
            continue
        with pointer.open('rb') as stream:
            data = stream.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            raise ValueError('Oversized current pointer')
        snapshot_id = str(json.loads(data)['snapshot_id'])
        if not VALID_ID.fullmatch(snapshot_id):
            raise ValueError('Invalid current snapshot ID')
        result.add(snapshot_id)
    for snapshot_id in result:
        directory = root / 'v1' / 'snapshots'
        if not any((directory / (snapshot_id + suffix)).is_file() for suffix in ('.json', '.json.gz')):
            raise ValueError('Current referenced snapshot is missing: ' + snapshot_id)
    return result


def prune(data_dir, apply=False, now=None):
    root = data_dir.resolve(strict=True)
    protected = current_ids(root)
    cutoff = (time.time() if now is None else now) - RETENTION_SECONDS
    candidates = []
    for kind in ('snapshots', 'catalogs'):
        directory = root / 'v1' / kind
        if directory.is_symlink():
            raise ValueError('Public data directory must not be a symlink')
        if not directory.exists():
            if kind == 'catalogs':
                continue
            raise ValueError('Snapshot directory is missing')
        if directory.resolve(strict=True) != directory or not directory.is_dir():
            raise ValueError('Public data directory must not be a symlink')
        for path in directory.iterdir():
            match = re.fullmatch(r'([A-Za-z0-9_-]{1,128})\.json(?:\.gz)?', path.name)
            if not match or match[1] in protected or path.is_symlink() or not path.is_file():
                continue
            info = path.stat()
            if info.st_mtime < cutoff:
                candidates.append((path, info))
    # Validate the entire directory/pointer set before the first deletion.
    removed = 0
    freed = 0
    for path, before in candidates:
        if apply:
            after = path.lstat()
            identity = lambda value: (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)
            if path.is_symlink() or identity(before) != identity(after):
                raise ValueError('Candidate changed during cleanup: ' + str(path))
            path.unlink()
            removed += 1
            freed += before.st_size
    return {'retention_hours': 24, 'protected_snapshot_ids': sorted(protected),
            'candidate_files': len(candidates), 'candidate_bytes': sum(info.st_size for _, info in candidates),
            'removed_files': removed, 'removed_bytes': freed, 'apply': apply}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--lock-file', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if args.apply and args.lock_file is None:
        parser.error('--apply requires the production refresh --lock-file')
    if args.apply:
        import fcntl
        with args.lock_file.open('a') as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print(json.dumps({'deferred': 'refresh/publication is running'}))
                return
            print(json.dumps(prune(args.data_dir, apply=True)))
    else:
        print(json.dumps(prune(args.data_dir)))


if __name__ == '__main__':
    main()
