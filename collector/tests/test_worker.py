import importlib.util
import json
from pathlib import Path
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'pipeline'), str(ROOT/'apps/api/app/services'), str(ROOT/'shared_http'), str(ROOT/'collector')]


@pytest.fixture
def worker(tmp_path, monkeypatch):
    key=tmp_path/'key'
    key.write_text('test-collector-key')
    monkeypatch.setenv('COLLECTOR_API_URL','http://127.0.0.1:18081')
    monkeypatch.setenv('COLLECTOR_RELEASE','test')
    monkeypatch.setenv('COLLECTOR_KEY_FILE',str(key))
    monkeypatch.setenv('COLLECTOR_DATA_DIR',str(tmp_path))
    monkeypatch.setattr(Path,'read_text',_mock_config(Path.read_text))
    spec=importlib.util.spec_from_file_location('collector_worker_test',ROOT/'collector/worker.py')
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _mock_config(original):
    def read(path,*args,**kwargs):
        if path.name=='collection-keywords.json' and not path.exists():
            return original(ROOT/'config/collection-keywords.json',*args,**kwargs)
        return original(path,*args,**kwargs)
    return read


def test_incremental_observations_are_acknowledged_in_order(worker, monkeypatch):
    import sqlite3
    job = dict(kind="inventory", token="test", id="job", created_at="2026-12-30T12:00:00+00:00")
    with sqlite3.connect(worker.DATA / "ldxp_crawler.db") as db:
        db.execute("CREATE TABLE candidates(token TEXT, status TEXT)")
        db.execute("INSERT INTO candidates VALUES ('store','success'), ('failed','error')")
        db.execute("""CREATE TABLE matches(id INTEGER PRIMARY KEY, token TEXT, product_key TEXT, product_url TEXT,
                    collected_at TEXT, stock_count INTEGER, product_status TEXT, listed_price REAL)""")
        for i, (shop, hour) in enumerate([("store", 11), ("failed", 12), ("store", 12), ("store", 13)], 1):
            db.execute("INSERT INTO matches VALUES (?,?,?,?,?,?,?,?)", (i, shop, str(i), f"https://wzyp.cn/item/{i}",
                       f"2026-12-30T{hour}:10:00+00:00", i, "有货", 23.5))
    monkeypatch.setattr(worker, "request", lambda *_: {"ok": False})
    assert worker.checkpoint_inventory(job, 0) == 0
    batches = []
    def accept(path, body):
        batches.append(body["observations"])
        return {"ok": True}
    monkeypatch.setattr(worker, "request", accept)
    assert worker.send_inventory(job, 0) == 4
    assert worker.send_inventory(job, 4) == 4
    assert len(batches) == 1 and [item["key"] for item in batches[0]] == ["3", "4"]
    assert batches[0][0]["price"] == "23.50"
    with sqlite3.connect(worker.DATA / "ldxp_crawler.db") as db:
        db.executemany("INSERT INTO matches VALUES (?,?,?,?,?,?,?,?)", (
            (i, "store", "x" * 301 if i == 5 else str(i), f"https://wzyp.cn/item/{i}",
             "2026-12-30T13:30:00+00:00", 1, "有货", 23.5) for i in range(5, 811)
        ))
    job["inventory_cursor"] = 4
    worker.drain_inventory(job, threading.Event())
    assert [len(part) for part in batches[1:]] == [399, 400, 6]
    assert batches[-1][-1]["key"] == "810" and job["inventory_cursor"] == 810


def test_heartbeat_catches_up_multiple_batches_but_yields_to_lease(worker, monkeypatch):
    observed = []
    def send(job, cursor):
        observed.append(cursor)
        return cursor + 400
    monkeypatch.setattr(worker, "checkpoint_inventory", send)
    readings = iter([0, 2, 4, 9])
    monkeypatch.setattr(worker.time, "monotonic", lambda: next(readings))
    job = {}
    lost = threading.Event()
    worker.drain_inventory(job, lost, deadline=8)
    assert observed == [0, 400, 800] and job["inventory_cursor"] == 1200
    lost.set()
    worker.drain_inventory(job, lost)
    assert len(observed) == 3


def test_worker_rejects_local_files_or_manifest_changes_before_collection(worker, monkeypatch):
    from uuid import uuid4
    job={'id':str(uuid4()),'release':'test','kind':'scan','token':'x',
         'sources':[{'connector':'merchant-json','source':'/etc/passwd'}]}
    with pytest.raises(ValueError):
        worker.collect(job,threading.Event())


@pytest.mark.parametrize('bundle_age,expected_fetches', [(0, 1), (3700, 2)])
def test_completed_sources_survive_failed_upload_and_are_not_refetched(worker, monkeypatch, bundle_age, expected_fetches):
    import os
    import time
    from datetime import datetime,timezone
    from uuid import uuid4
    from collector_protocol import parse_bundle
    job={'id':str(uuid4()),'release':'test','kind':'scan','token':'x',
         'sources':[{'connector':'16688','source':'https://www.16688.store/shop/S1','intake_ids':[]}]}
    calls=[]
    monkeypatch.setattr(worker,'scan',lambda *args:None)
    def load(source):
        calls.append(source)
        yield {'token':'16688-S1','shop_url':source,'source_platform':'16688','product_name':'Team 5x','product_url':'https://www.16688.store/goods/G1','product_key':'16688:G1'}
    monkeypatch.setattr(worker,'get_connector',lambda name:load)
    class Client:
        def __init__(self,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def put(self,*args,**kwargs):raise ConnectionError('upload disconnected')
    monkeypatch.setattr(worker.httpx,'Client',Client)
    with pytest.raises(ConnectionError):worker.collect(job,threading.Event())
    # A long scan may finish after its first source checkpoints expire. Retry
    # the complete bundle, keeping all original observation times intact.
    directory=worker.DATA/'jobs'/job['id']
    checkpoint=directory/'0.status.json'
    os.utime(checkpoint, (time.time()-3700, time.time()-3700))
    completed=(directory/'result.jsonl.gz').read_bytes()
    if bundle_age:
        os.utime(directory/'result.jsonl.gz', (time.time()-bundle_age, time.time()-bundle_age))
    with pytest.raises(ConnectionError):worker.collect(job,threading.Event())
    assert len(calls)==expected_fetches
    path=worker.DATA/'jobs'/job['id']/'result.jsonl.gz'
    if not bundle_age:
        assert path.read_bytes()==completed
    result=parse_bundle(path,job['id'],job['sources'],worker.DATA/'decoded')
    assert result[0]['count']==1


def test_failed_source_discards_partial_records(worker, monkeypatch):
    from uuid import uuid4
    import gzip
    job={'id':str(uuid4()),'release':'test','kind':'scan','token':'x','sources':[{'connector':'16688','source':'https://www.16688.store/shop/S1'}]}
    monkeypatch.setattr(worker,'scan',lambda *args:None)
    def broken(source):
        yield {'token':'16688-S1','shop_url':source,'source_platform':'16688','product_name':'Team','product_url':'https://www.16688.store/goods/G1','product_key':'16688:G1'}
        raise OSError('timeout')
    monkeypatch.setattr(worker,'get_connector',lambda _:broken)
    class Response:
        def raise_for_status(self):pass
    class Client:
        def __init__(self,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def put(self,*args,**kwargs):return Response()
    monkeypatch.setattr(worker.httpx,'Client',Client)
    worker.collect(job,threading.Event())
    path=worker.DATA/'jobs'/job['id']/'result.jsonl.gz'
    rows=[json.loads(line) for line in gzip.open(path,'rt')]
    assert not any(row['type']=='record' for row in rows)
    assert next(row for row in rows if row['type']=='end')['status']=='fetch_failed'


def test_hourly_jobs_reuse_16688_without_refetching_or_retimestamping(worker, monkeypatch):
    import gzip
    import time
    from datetime import datetime,timezone
    from uuid import uuid4
    now=[time.time()]
    stamp=datetime.now(timezone.utc).isoformat()
    monkeypatch.setenv('COLLECTOR_16688_CACHE','true')
    monkeypatch.setattr(worker.source_cache.time,'time',lambda:now[0])
    calls=[];observed=[]
    source='https://www.16688.store/shop/S1'
    def records(url):
        calls.append(url)
        yield {'token':'16688-S1','shop_url':url,'source_platform':'16688','product_name':'ChatGPT Plus',
               'product_url':'https://www.16688.store/goods/G1','product_key':'16688:G1','observed_at':stamp}
    def deliver(job,bundle,lost):
        rows=[json.loads(line) for line in gzip.open(bundle,'rt')]
        observed.append(next(row['record']['observed_at'] for row in rows if row['type']=='record'))
    monkeypatch.setattr(worker,'get_connector',lambda _:records)
    monkeypatch.setattr(worker,'deliver_bundle',deliver)
    for elapsed in (0,3600,6*3600):
        now[0]+=elapsed
        worker.collect({'id':str(uuid4()),'release':'test','kind':'scan','token':'x',
                        'sources':[{'connector':'16688','source':source}]},threading.Event())
    assert len(calls)==2
    assert observed==[stamp,stamp,stamp]


def test_capacity_failure_aborts_batch_instead_of_publishing_empty_source(worker, monkeypatch):
    from uuid import uuid4
    job = {'id': str(uuid4()), 'release': 'test', 'kind': 'scan', 'token': 'x',
           'sources': [{'connector': '16688', 'source': 'https://www.16688.store/shop/S1'}]}
    monkeypatch.setattr(worker, 'scan', lambda *args: None)
    monkeypatch.setattr(worker, 'MAX_LINE', 64)
    monkeypatch.setattr(worker, 'get_connector', lambda _: lambda source: iter([{
        'token': '16688-S1', 'shop_url': source, 'source_platform': '16688',
        'product_name': 'Team', 'product_url': 'https://www.16688.store/goods/G1', 'product_key':'16688:G1'}]))
    with pytest.raises(worker.CollectionCapacityError):
        worker.collect(job, threading.Event())
    assert not (worker.DATA / 'jobs' / job['id'] / '0.status.json').exists()


def test_partial_discovery_does_not_skip_browser_discovery(worker, monkeypatch):
    calls = []
    def command(args, lost, **kwargs):
        calls.append(args[2])
        return {'failures': {'normalize': 2, 'bing': 1}}
    monkeypatch.setattr(worker, 'run_command', command)
    worker.discover(threading.Event())
    assert calls == ['discover-sources', 'discover']


def test_non_ldxp_batch_does_not_require_browser_scan(worker, monkeypatch):
    from uuid import uuid4
    job={'id':str(uuid4()),'release':'test','kind':'scan','token':'x',
         'sources':[{'connector':'16688','source':'https://www.16688.store/shop/S1','shop_token':'16688-S1'}]}
    called=[]
    monkeypatch.setattr(worker,'scan',lambda *args: called.append(True))
    def load(source, *, category_cache, verified_token):
        assert category_cache is worker.CATEGORIES and verified_token == "16688-S1"
        yield {'token':'16688-S1','shop_url':source,'source_platform':'16688','product_name':'Team',
               'product_url':'https://www.16688.store/goods/G1','product_key':'16688:G1'}
    monkeypatch.setattr(worker,'get_connector',lambda name:load)
    class Response:
        def raise_for_status(self):pass
    class Client:
        def __init__(self,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def put(self,*args,**kwargs):return Response()
    monkeypatch.setattr(worker.httpx,'Client',Client)
    worker.collect(job,threading.Event())
    assert called == []
    status = json.loads((worker.DATA / "jobs" / job["id"] / "0.status.json").read_text())
    assert status["status"] == "ok" and status["count"] == 1


def test_disabled_browser_rejects_old_ldxp_manifest_before_any_io(worker, monkeypatch):
    from uuid import uuid4
    monkeypatch.setenv('COLLECTOR_LDXP_ENABLED','false')
    job={'id':str(uuid4()),'release':'test','kind':'scan','token':'x','sources':[{'connector':'ldxp','source':'/data/ldxp_crawler.db'}]}
    with pytest.raises(worker.TaskPolicyError):worker.collect(job,threading.Event())
    assert not (worker.DATA/'jobs'/job['id']).exists()


def test_inventory_scans_every_matched_shop_and_enables_lanes_only_with_a_proxy_pool(worker, monkeypatch):
    for name in ('COLLECTOR_LDXP_PROXY_FILE', 'COLLECTOR_LDXP_WORKERS', 'COLLECTOR_LDXP_INVENTORY_LIMIT', 'COLLECTOR_LDXP_EXTRA_SCAN'):
        monkeypatch.delenv(name, raising=False)
    assert worker.ldxp_scan_passes('inventory') == [['--matched-only', '--limit', '0'], ['--limit', '60']]
    assert worker.ldxp_scan_passes('scan') == [['--limit', '100']]
    monkeypatch.setenv('COLLECTOR_LDXP_WORKERS', '4')
    assert worker.ldxp_scan_passes('scan') == [['--limit', '100']]
    monkeypatch.setenv('COLLECTOR_LDXP_PROXY_FILE', '/secrets/ldxp-proxies.txt')
    lanes = ['--workers', '4', '--proxy-file', '/secrets/ldxp-proxies.txt']
    assert worker.ldxp_scan_passes('inventory') == [['--matched-only', '--limit', '0', *lanes], ['--limit', '60', *lanes]]
    monkeypatch.setenv('COLLECTOR_LDXP_WORKERS', '50')
    assert worker.ldxp_scan_passes('scan')[0][2:4] == ['--workers', '8']
    monkeypatch.setenv('COLLECTOR_LDXP_INVENTORY_LIMIT', '120')
    monkeypatch.setenv('COLLECTOR_LDXP_EXTRA_SCAN', '0')
    passes = worker.ldxp_scan_passes('inventory')
    assert len(passes) == 1 and passes[0][:3] == ['--matched-only', '--limit', '120']


@pytest.mark.parametrize('runs,ok', [
    ([(10, 9, 0), (5, 5, 0)], True),
    ([(10, 9, 0), (0, 0, 0)], True),     # nothing left for the bounded extra pass
    ([(10, 0, 0)], False),               # matched pass produced nothing
    ([(10, 9, 0), (5, 0, 0)], False),    # extra pass attempted shops but none succeeded
    ([(10, 9, 1)], False),               # circuit breaker
])
def test_scan_requires_successful_passes(worker, monkeypatch, tmp_path, runs, ok):
    import sqlite3
    monkeypatch.setattr(worker, 'DATA', tmp_path)
    monkeypatch.setenv('COLLECTOR_LDXP_EXTRA_SCAN', '60')
    with sqlite3.connect(str(tmp_path / 'ldxp_crawler.db')) as db:
        db.execute('CREATE TABLE scan_runs (id INTEGER PRIMARY KEY, attempted INT, successful INT, circuit_broken INT)')
    pending = list(runs)

    def fake_run(_args, _lost):
        attempted, successful, broken = pending.pop(0)
        with sqlite3.connect(str(tmp_path / 'ldxp_crawler.db')) as db:
            db.execute('INSERT INTO scan_runs (attempted, successful, circuit_broken) VALUES (?, ?, ?)',
                       (attempted, successful, broken))

    monkeypatch.setattr(worker, 'run_command', fake_run)
    if ok:
        worker.scan('inventory', threading.Event())
    else:
        with pytest.raises(RuntimeError):
            worker.scan('inventory', threading.Event())


def test_direct_shops_run_serially_beside_independent_origins(worker, monkeypatch):
    import gzip
    from uuid import uuid4

    monkeypatch.setenv("COLLECTOR_HTTP_WORKERS", "3")
    monkeypatch.delenv("COLLECTOR_16688_PROXY_POOL_FILE", raising=False)
    sources = [{"connector": "16688", "source": f"https://www.16688.store/shop/S{i}"} for i in range(4)]
    sources.append({"connector": "schema-org", "source": "https://independent.example/"})
    started = threading.Event()
    independent = threading.Event()
    seen = []
    overlap = []

    def load(url):
        if "independent" in url:
            overlap.append(started.wait(2))
            independent.set()
        else:
            seen.append(url)
            if url.endswith("/S0"):
                started.set()
                overlap.append(independent.wait(2) and len(seen) == 1)
        return []

    monkeypatch.setattr(worker, "get_connector", lambda _: load)
    delivered = []
    monkeypatch.setattr(worker, "deliver_bundle", lambda job, bundle, lost: delivered.append(bundle))
    worker.collect({"id": str(uuid4()), "release": "test", "kind": "scan", "sources": sources}, threading.Event())
    assert overlap == [True, True]
    assert seen == [s["source"] for s in sources[:-1]]
    with gzip.open(delivered[0], "rt") as file:
        rows = [json.loads(line) for line in file]
    assert [row["source"] for row in rows if row["type"] == "source"] == [s["source"] for s in sources]


def test_concurrent_http_workers_preserve_bundle_order_and_abort_on_capacity_error(worker, monkeypatch):
    import gzip
    import time
    from uuid import uuid4
    from collector_protocol import parse_bundle
    monkeypatch.setenv('COLLECTOR_HTTP_WORKERS', '4')
    monkeypatch.setenv('COLLECTOR_16688_PROXY_POOL_FILE', '/secrets/test-pool')
    sources = [{'connector': '16688', 'source': f'https://www.16688.store/shop/S{i}'} for i in range(6)]
    active = {'cur': 0, 'peak': 0}
    lock = threading.Lock()

    def load(source):
        code = source.rsplit('/', 1)[-1]
        with lock:
            active['cur'] += 1
            active['peak'] = max(active['peak'], active['cur'])
        try:
            time.sleep(0.03)
            yield {'token': f'16688-{code}', 'shop_url': source, 'source_platform': '16688',
                   'product_name': f'Plan {code}', 'product_url': f'https://www.16688.store/goods/{code}G1',
                   'product_key': f'16688:{code}G1'}
        finally:
            with lock:
                active['cur'] -= 1

    monkeypatch.setattr(worker, 'get_connector', lambda _: load)
    delivered = []
    monkeypatch.setattr(worker, 'deliver_bundle', lambda job, bundle, lost: delivered.append(bundle))
    job_id = str(uuid4())
    worker.collect({'id': job_id, 'release': 'test', 'kind': 'scan', 'token': 'x', 'sources': sources}, threading.Event())
    assert active['peak'] >= 2
    assert len(delivered) == 1
    parsed = parse_bundle(delivered[0], job_id, sources, worker.DATA / 'decoded')
    assert len(parsed) == len(sources)
    assert all(item['status'] == 'ok' and item['count'] == 1 for item in parsed)
    rows = [json.loads(line) for line in gzip.open(delivered[0], 'rt')]
    source_rows = [row for row in rows if row['type'] == 'source']
    assert [row['index'] for row in source_rows] == list(range(len(sources)))
    assert [row['source'] for row in source_rows] == [spec['source'] for spec in sources]

    # Capacity overflow in any worker aborts the concurrent batch instead of delivering.
    monkeypatch.setattr(worker, 'MAX_LINE', 64)
    with pytest.raises(worker.CollectionCapacityError):
        worker.collect({'id': str(uuid4()), 'release': 'test', 'kind': 'scan', 'token': 'x', 'sources': sources[:2]}, threading.Event())


def test_worker_supports_env_key_and_version_file_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv('COLLECTOR_KEY_FILE', raising=False)
    monkeypatch.setenv('COLLECTOR_WORKER_KEY', 'main-host-collector-key')
    monkeypatch.setenv('COLLECTOR_API_URL', 'http://api:8000')
    monkeypatch.setenv('COLLECTOR_RELEASE', '')
    monkeypatch.setenv('COLLECTOR_DATA_DIR', str(tmp_path))
    fake_version = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
    orig_is_file = Path.is_file
    orig_read_text = Path.read_text

    def mock_is_file(path):
        if path == ROOT / 'collector' / 'VERSION':
            return True
        return orig_is_file(path)

    def mock_read_text(path, *args, **kwargs):
        if path == ROOT / 'collector' / 'VERSION':
            return fake_version
        if path.name == 'collection-keywords.json' and not path.exists():
            return orig_read_text(ROOT / 'config/collection-keywords.json', *args, **kwargs)
        return orig_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'is_file', mock_is_file)
    monkeypatch.setattr(Path, 'read_text', mock_read_text)
    spec = importlib.util.spec_from_file_location('collector_worker_env_test', ROOT / 'collector/worker.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.KEY == 'main-host-collector-key'
    assert module.RELEASE == fake_version
