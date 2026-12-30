import gzip
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import select

from common import session_for, CatalogSnapshot
from app.database import Base as ApiBase
from app.models import CollectorJob
from app.services.collector_protocol import SCHEMA
from app.services import notification_hub
from collector_jobs import enqueue, enqueue_followups, publish_ready
from connectors import CONNECTORS


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    import export_snapshot
    monkeypatch.setattr(export_snapshot, 'DEFAULT_OUTPUT_DIR', tmp_path / 'public')
    monkeypatch.setattr(notification_hub, 'dispatch_price_changes', lambda *args, **kwargs: None)
    db = session_for('sqlite://')
    ApiBase.metadata.create_all(db.get_bind())
    yield db, tmp_path
    db.close()


def test_scheduler_deduplicates_each_lane_and_runs_ldxp_beside_catalog(runtime):
    db, _ = runtime
    scan = enqueue(db, 'scan', 'test')
    duplicate_scan = enqueue(db, 'scan', 'test')
    inventory = enqueue(db, 'inventory', 'test')
    duplicate_inventory = enqueue(db, 'inventory', 'test')
    discovery = enqueue(db, 'discover', 'test')
    assert scan['created'] and not duplicate_scan['created'] and scan['job_id'] == duplicate_scan['job_id']
    assert inventory['created'] and not duplicate_inventory['created'] and inventory['job_id'] == duplicate_inventory['job_id']
    assert len({scan['job_id'], inventory['job_id'], discovery['job_id']}) == 3
    lanes = {db.get(CollectorJob, item['job_id']).active_lane for item in (scan, inventory, discovery)}
    assert lanes == {'catalog', 'ldxp', 'discovery'}
    assert [s['connector'] for s in db.get(CollectorJob, inventory['job_id']).sources] == ['ldxp']
    assert all(s['connector'] != 'ldxp' for s in db.get(CollectorJob, scan['job_id']).sources)


@pytest.mark.parametrize("kind,minute", [("scan", 0), ("inventory", 30)])
def test_hourly_overrun_runs_once_after_the_previous_job_finishes(runtime, monkeypatch, kind, minute):
    db, _ = runtime
    boundary = datetime(2026, 12, 15, 8, minute, tzinfo=timezone.utc)
    monkeypatch.setattr("collector_jobs.utcnow", lambda: boundary + timedelta(seconds=5))
    job = db.get(CollectorJob, enqueue(db, kind, "test")["job_id"])
    job.created_at = boundary + timedelta(seconds=1)
    job.status = "running"
    db.commit()
    assert not enqueue(db, kind, "test")["created"]
    assert job.followup_kind == ""
    job.created_at = boundary - timedelta(minutes=58)
    db.commit()
    for _ in range(2):
        assert not enqueue(db, kind, "test")["created"]
        enqueue_followups(db, "test")
    assert job.followup_kind == kind
    assert db.query(CollectorJob).count() == 1
    job.status, job.active_lane = "published", None
    job.updated_at = boundary - timedelta(seconds=4)
    db.commit()
    enqueue_followups(db, "other-release")
    assert db.query(CollectorJob).count() == 1
    enqueue_followups(db, "test")
    enqueue_followups(db, "test")
    assert job.followup_kind == ""
    db.refresh(job)
    assert job.updated_at.replace(tzinfo=timezone.utc) == boundary - timedelta(seconds=4)
    assert db.query(CollectorJob).count() == 2
    assert db.query(CollectorJob).filter_by(status="queued").one().kind == kind


def test_inventory_due_during_hot_refresh_runs_once_afterwards(runtime, monkeypatch):
    db, _ = runtime
    monkeypatch.setattr("app.services.offer_probe.select_hot_ldxp_shop_tokens", lambda *a, **k: ["test-shop"])
    hot = db.get(CollectorJob, enqueue(db, "hot_ldxp", "test")["job_id"])
    for _ in range(2):
        assert not enqueue(db, "inventory", "test")["created"]
    assert hot.followup_kind == "inventory"
    hot.status, hot.active_lane = "published", None
    db.commit()
    enqueue_followups(db, "test")
    enqueue_followups(db, "test")
    assert db.query(CollectorJob).filter_by(active_lane="ldxp").one().kind == "inventory"
    assert db.query(CollectorJob).count() == 2


def test_ldxp_lane_is_not_created_when_ldxp_collection_is_disabled(runtime, monkeypatch):
    db, _ = runtime
    monkeypatch.setenv('COLLECTOR_LDXP_ENABLED', 'false')
    result = enqueue(db, 'inventory', 'test')
    assert result['created'] is False and result['status'] == 'empty'
    assert not list(db.scalars(select(CollectorJob)))


def test_partial_migration_omits_ldxp_from_oracle_manifest(runtime, monkeypatch):
    from app.models import SourceIntake
    db, _ = runtime
    db.add(SourceIntake(source_type='16688', detected_platform='16688', source_key='https://www.16688.store/shop/S1',
        source_url='https://www.16688.store/shop/S1',contact_email='',status='approved'))
    db.commit()
    monkeypatch.setenv('COLLECTOR_LDXP_ENABLED', 'false')
    result = enqueue(db, 'scan', 'test')
    job = db.get(CollectorJob, result['job_id'])
    assert all(source['connector'] != 'ldxp' for source in job.sources)


@pytest.mark.parametrize("local_source", ["ldxp", "ldxp_hot"])
def test_oracle_publication_preserves_newer_local_ldxp_prices(runtime, monkeypatch, local_source):
    from app.models import SourceIntake
    from common import Offer,Shop
    from publish_catalog import publish_sources,SourceSpec
    db,directory=runtime
    write_job_bundle(db,directory,ldxp_record())
    publish_ready(db,directory,release='test')
    db.add(SourceIntake(source_type='16688',detected_platform='16688',source_key='https://www.16688.store/shop/S1',
        source_url='https://www.16688.store/shop/S1',contact_email='',status='approved'))
    db.commit()
    monkeypatch.setenv('COLLECTOR_LDXP_ENABLED','false')
    job=db.get(CollectorJob,enqueue(db,'scan','test')['job_id'])
    job.status,job.result_file='collected',job.id+'-remote.gz'
    row={**ldxp_record(),'token':'16688-S1','source_platform':'16688','shop_url':'https://www.16688.store/shop/S1',
        'product_url':'https://www.16688.store/goods/G1','product_key':'16688:G1','listed_price':'60'}
    rows=[{'type':'header','schema':SCHEMA,'job_id':job.id},{'type':'source','index':0,**job.sources[0]},
          {'type':'record','record':row},{'type':'end','count':1,'status':'ok'},{'type':'complete','sources':1}]
    (directory/job.result_file).write_bytes(gzip.compress(('\n'.join(json.dumps(r) for r in rows)+'\n').encode()))
    db.commit()
    monkeypatch.setitem(CONNECTORS,'ldxp',lambda source:iter([{**ldxp_record(),'listed_price':'75'}]))
    local=publish_sources(db,[SourceSpec('ldxp','ignored')],source_label=local_source,carry_forward_current=True)
    assert local.snapshot_id>job.baseline_snapshot_id
    remote=publish_ready(db,directory,release='test')
    offers=db.execute(select(Shop.platform,Offer.price).join(Offer,Offer.shop_id==Shop.id)
        .where(Offer.snapshot_id==remote['snapshot_id'])).all()
    assert {platform:float(price) for platform,price in offers}=={'ldxp':75.0,'16688':60.0}
    intake=db.scalar(select(SourceIntake).where(SourceIntake.source_type=='16688'))
    intake.status='disabled'
    db.commit()
    empty=db.get(CollectorJob,enqueue(db,'scan','test')['job_id'])
    assert empty.sources==[]
    empty.status,empty.result_file='collected',empty.id+'-empty.gz'
    (directory/empty.result_file).write_bytes(gzip.compress(('\n'.join(json.dumps(row) for row in [
        {'type':'header','schema':SCHEMA,'job_id':empty.id},{'type':'complete','sources':0}])+'\n').encode()))
    db.commit()
    cleaned=publish_ready(db,directory,release='test')
    assert list(db.scalars(select(Shop.platform).join(Offer,Offer.shop_id==Shop.id).where(Offer.snapshot_id==cleaned['snapshot_id'])))==['ldxp']


@pytest.mark.parametrize('keep_prior',[True,False])
def test_partial_publication_rejects_catalog_rollback(runtime,keep_prior):
    from publish_catalog import _publish_prepared_sources
    from common import utcnow
    db,_=runtime
    first=CatalogSnapshot(source='ldxp',published_at=utcnow())
    db.add(first);db.commit()
    second=CatalogSnapshot(source='ldxp',published_at=utcnow())
    db.add(second);db.commit()
    second.published_at=None
    if not keep_prior:first.published_at=None
    db.commit()
    with pytest.raises(RuntimeError,match='catalog changed'):
        _publish_prepared_sources(db,[],[],expected_snapshot_id=second.id,expected_intakes={},source_label='test',
            carry_forward_current=False,dry_run=False,started_at=utcnow(),preserve_local_ldxp=True)


def test_uploaded_collection_publishes_without_fetching_again_and_replay_does_not_duplicate(runtime, monkeypatch):
    db, directory = runtime
    result = enqueue(db, 'inventory', 'test')
    job = db.get(CollectorJob, result['job_id'])
    job.status = 'collected'
    job.result_file = job.id + '-result.jsonl.gz'
    record = {'token': 'test-shop', 'product_name': 'ChatGPT Plus 月卡 独享', 'product_url': 'https://wzyp.cn/item/abc',
              'shop_url': 'https://wzyp.cn/shop/test-shop', 'shop_name': 'Test shop', 'product_key': 'abc',
              'listed_price': '80', 'currency': 'CNY', 'stock_count': 1, 'product_status': 'in_stock',
              'source_platform': 'ldxp', 'observed_at': datetime.now(timezone.utc).isoformat()}
    lines = [{'type': 'header', 'schema': SCHEMA, 'job_id': job.id}, {'type':'source','index':0,**job.sources[0]},
             {'type':'record','record':record}, {'type':'end','status':'ok','count':1}, {'type':'complete','sources':1}]
    (directory/job.result_file).write_bytes(gzip.compress(('\n'.join(json.dumps(x) for x in lines)+'\n').encode()))
    db.commit()
    def no_fetch(*args):
        pytest.fail('publisher must not fetch external data')
    monkeypatch.setitem(CONNECTORS, 'ldxp', no_fetch)
    published = publish_ready(db, directory, release="test")
    assert published['published'] and db.get(CollectorJob, job.id).status == 'published'
    assert not publish_ready(db, directory, release="test")['published']
    assert len(list(db.scalars(select(CatalogSnapshot)))) == 1


def test_main_host_platform_feed_joins_scan_batches_and_inventory_carries_it_forward(runtime, monkeypatch):
    from common import Offer, Shop
    from connectors import kmdian
    db, directory = runtime
    monkeypatch.setenv("KMDIAN_API_KEY", "test-app.test-secret")
    calls = []
    records = [{
        **ldxp_record(), "token": "kmdian-S1", "source_platform": "kmdian",
        "shop_url": "https://www.kmdian.com/shop/S1",
        "product_url": "https://www.kmdian.com/item/KM1", "product_key": "kmdian:KM1",
    }]

    def load_platform(source):
        assert not db.in_transaction()
        assert source == kmdian.API_URL
        calls.append(source)
        yield from records

    monkeypatch.setitem(CONNECTORS, "kmdian", load_platform)
    job = write_job_bundle(db, directory, ldxp_record())
    job.kind = "scan"
    db.commit()
    assert all(source["connector"] != "kmdian" for source in job.sources)
    assert "test-secret" not in json.dumps(job.sources)
    first = publish_ready(db, directory, release="test")
    assert {item["connector"] for item in first["imports"]} == {"ldxp", "kmdian"}
    assert len(calls) == 1
    assert len(list(db.scalars(select(Offer).where(Offer.snapshot_id == first["snapshot_id"])))) == 2

    write_job_bundle(db, directory, ldxp_record())
    inventory = publish_ready(db, directory, release="test")
    assert len(calls) == 1
    assert len(list(db.scalars(select(Offer).where(Offer.snapshot_id == inventory["snapshot_id"])))) == 2

    records.clear()
    job = write_job_bundle(db, directory, ldxp_record())
    job.kind = "scan"
    db.commit()
    last = publish_ready(db, directory, release="test")
    assert len(calls) == 2
    assert list(db.scalars(select(Shop.platform).join(Offer).where(Offer.snapshot_id == last["snapshot_id"]))) == ["ldxp"]
    assert not publish_ready(db, directory, release="test")["published"]
    assert len(calls) == 2


def test_platform_failure_retains_prior_observations_in_remote_scan_publication(runtime, monkeypatch):
    from common import Offer, Shop
    from connectors.base import SourceFetchError
    from publish_catalog import SourceSpec, publish_sources
    from connectors import kmdian
    db, directory = runtime
    monkeypatch.setenv("KMDIAN_API_KEY", "test-app.test-secret")
    row = {**ldxp_record(), "token": "kmdian-S1", "source_platform": "kmdian"}
    monkeypatch.setitem(CONNECTORS, "kmdian", lambda _: iter([row]))
    publish_sources(db, [SourceSpec("kmdian", kmdian.API_URL)])
    previous = db.query(Offer).one()
    price, observed = previous.price, previous.observed_at
    db.rollback()

    def fail(_):
        raise SourceFetchError("upstream unavailable")

    monkeypatch.setitem(CONNECTORS, "kmdian", fail)
    job = write_job_bundle(db, directory, ldxp_record())
    job.kind = "scan"
    db.commit()
    result = publish_ready(db, directory, release="test")
    assert result["published"]
    assert result["imports"][-1]["status"] == "fetch_failed"
    assert result["imports"][-1]["retained"] == 1
    db.expire_all()
    retained = db.query(Offer).join(Shop).filter(Shop.platform == "kmdian").one()
    assert (retained.price, retained.observed_at) == (price, observed)
    assert retained.snapshot_id == result["snapshot_id"]


def test_missing_platform_key_refuses_to_publish_over_existing_platform(runtime, monkeypatch):
    from common import Offer, Shop
    from connectors import kmdian
    from publish_catalog import SourceSpec, publish_sources
    db, directory = runtime
    row = {**ldxp_record(), "token": "kmdian-S1", "source_platform": "kmdian"}
    monkeypatch.setitem(CONNECTORS, "kmdian", lambda _: iter([row]))
    publish_sources(db, [SourceSpec("kmdian", kmdian.API_URL)])
    monkeypatch.delenv(kmdian.API_KEY_ENV, raising=False)
    job = write_job_bundle(db, directory, ldxp_record())
    job.kind = "scan"
    db.commit()
    with pytest.raises(RuntimeError, match="KMDian source is not included"):
        publish_ready(db, directory, release="test")
    assert db.get(CollectorJob, job.id).status == "failed"
    assert db.query(CatalogSnapshot).count() == 1


def test_direct_publication_rejects_cross_platform_shop_token(runtime, monkeypatch):
    from connectors import kmdian
    from publish_catalog import SourceSpec, SourceImportError, publish_sources
    from common import Shop
    db, _ = runtime
    db.add(Shop(token="kmdian-S1", name="Existing", source_url="https://wzyp.cn/shop/S1", platform="ldxp"))
    db.commit()
    monkeypatch.setitem(CONNECTORS, "kmdian", lambda _: iter([{
        **ldxp_record(), "token": "kmdian-S1", "source_platform": "kmdian",
        "shop_url": "https://www.kmdian.com/shop/S1",
        "product_url": "https://www.kmdian.com/item/KM1", "product_key": "kmdian:KM1",
    }]))
    with pytest.raises(SourceImportError, match="belongs to platform"):
        publish_sources(db, [SourceSpec("kmdian", kmdian.API_URL)])
    assert db.scalar(select(Shop.platform).where(Shop.token == "kmdian-S1")) == "ldxp"


def test_missing_key_is_checked_after_rebasing_over_local_inventory(runtime, monkeypatch):
    from connectors import kmdian
    from publish_catalog import SourceSpec, SourceImportError, publish_sources
    from common import Offer
    db, directory = runtime
    monkeypatch.setitem(CONNECTORS, "kmdian", lambda _: iter([{
        **ldxp_record(), "token": "kmdian-S1", "source_platform": "kmdian",
    }]))
    publish_sources(db, [SourceSpec("kmdian", kmdian.API_URL)])
    monkeypatch.delenv(kmdian.API_KEY_ENV, raising=False)
    monkeypatch.setenv("COLLECTOR_LDXP_ENABLED", "false")
    job = db.get(CollectorJob, enqueue(db, "scan", "test")["job_id"])
    job.status, job.result_file = "collected", job.id + "-empty.gz"
    rows = [{"type": "header", "schema": SCHEMA, "job_id": job.id},
            {"type": "complete", "sources": 0}]
    (directory / job.result_file).write_bytes(gzip.compress(
        ("\n".join(json.dumps(row) for row in rows) + "\n").encode(),
    ))
    db.commit()
    monkeypatch.setitem(CONNECTORS, "ldxp", lambda _: iter([ldxp_record()]))
    local = publish_sources(db, [SourceSpec("ldxp", "ignored")],
                            source_label="ldxp", carry_forward_current=True)
    with pytest.raises(SourceImportError, match="KMDian source is not included"):
        publish_ready(db, directory, release="test")
    assert db.query(Offer).filter(Offer.snapshot_id == local.snapshot_id).count() == 2


def test_retry_exhaustion_frees_lane_for_a_new_batch(runtime):
    db, _ = runtime
    first = enqueue(db, 'inventory', 'test')
    job = db.get(CollectorJob, first['job_id'])
    job.status='running'
    job.attempts=5
    job.lease_expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)
    db.commit()
    second=enqueue(db,'inventory','test')
    assert second['created'] and first['job_id'] != second['job_id']


def test_new_release_retires_queued_old_release_and_scan_is_not_starved(runtime):
    db,_=runtime
    old=enqueue(db,'inventory','old')
    new=enqueue(db,'inventory','new')
    assert new['created'] and old['job_id'] != new['job_id']
    assert db.get(CollectorJob,old['job_id']).status=='failed'
    scan=enqueue(db,'scan','new')
    assert scan['created'] and scan['job_id'] != new['job_id']


def test_baseline_is_saved_before_any_remote_collection(runtime):
    db,_=runtime
    snapshot=CatalogSnapshot(published_at=datetime.now(timezone.utc))
    db.add(snapshot)
    db.commit()
    task=enqueue(db,'inventory','test')
    assert db.get(CollectorJob,task['job_id']).baseline_snapshot_id==snapshot.id


def test_missing_legacy_approval_database_prevents_migration(runtime):
    from collector_jobs import import_legacy_approvals
    db,path=runtime
    with pytest.raises(ValueError,match='approval database'):
        import_legacy_approvals(db,path/'missing.db')


def write_job_bundle(db, directory, record):
    result = enqueue(db, 'inventory', 'test')
    job = db.get(CollectorJob, result['job_id'])
    job.status, job.result_file = 'collected', job.id + '-result.jsonl.gz'
    rows = [{'type': 'header', 'schema': SCHEMA, 'job_id': job.id}, {'type': 'source', 'index': 0, **job.sources[0]},
            {'type': 'record', 'record': record}, {'type': 'end', 'status': 'ok', 'count': 1}, {'type': 'complete', 'sources': 1}]
    (directory / job.result_file).write_bytes(gzip.compress(('\n'.join(json.dumps(row) for row in rows) + '\n').encode()))
    db.commit()
    return job


def ldxp_record():
    return {'token': 'test-shop', 'product_name': 'ChatGPT Plus 月卡 独享', 'product_url': 'https://wzyp.cn/item/abc',
            'shop_url': 'https://wzyp.cn/shop/test-shop', 'source_platform': 'ldxp',
            'product_key': 'abc', 'listed_price': '80', 'stock_count':1, 'product_status':'in_stock',
            'observed_at': datetime.now(timezone.utc).isoformat()}


def test_inventory_only_completes_probes_covered_by_collection_time(runtime):
    from app.models import OfferProbeRequest
    from common import Offer
    db, directory = runtime
    write_job_bundle(db, directory, ldxp_record())
    publish_ready(db, directory, release="test")
    requested = datetime.now(timezone.utc) - timedelta(seconds=30)
    probe = OfferProbeRequest(offer_id=db.scalar(select(Offer.id)), platform="ldxp",
                              target_key="test-shop", created_at=requested)
    db.add(probe)
    db.commit()
    for offset, expected in [(-5, "pending"), (5, "done")]:
        observed = requested + timedelta(seconds=offset)
        write_job_bundle(db, directory, {**ldxp_record(), "observed_at": observed.isoformat()})
        assert publish_ready(db, directory, release="test")["published"]
        db.refresh(probe)
        assert probe.status == expected


def test_invalid_onboarding_identity_cannot_commit_snapshot(runtime):
    db, directory = runtime
    job = write_job_bundle(db, directory, {**ldxp_record(), 'intake_id': 999, 'intake_attempt_count': 1})
    with pytest.raises(ValueError, match='onboarding identity'):
        publish_ready(db, directory, release='test')
    assert db.get(CollectorJob, job.id).status == 'failed'
    assert not list(db.scalars(select(CatalogSnapshot)))


def test_snapshot_advanced_during_collection_rejects_stale_batch(runtime):
    db, directory = runtime
    first = CatalogSnapshot(published_at=datetime.now(timezone.utc))
    db.add(first)
    db.commit()
    job = write_job_bundle(db, directory, ldxp_record())
    # A batch that does not rebase (a catalog-lane batch carrying LDXP from an older
    # release) must not overwrite a newer catalog.
    job.kind, job.active_lane = 'scan', 'catalog'
    db.add(CatalogSnapshot(published_at=datetime.now(timezone.utc)))
    db.commit()
    with pytest.raises(RuntimeError, match='catalog changed'):
        publish_ready(db, directory, release='test')
    assert db.get(CollectorJob, job.id).status == 'failed'
    assert len(list(db.scalars(select(CatalogSnapshot)))) == 2


def test_ldxp_lane_refresh_rebases_over_a_catalog_publication(runtime):
    db, directory = runtime
    db.add(CatalogSnapshot(published_at=datetime.now(timezone.utc)))
    db.commit()
    job = write_job_bundle(db, directory, ldxp_record())
    intervening = CatalogSnapshot(published_at=datetime.now(timezone.utc), source='collector:other')
    db.add(intervening)
    db.commit()
    result = publish_ready(db, directory, release='test')
    assert result['published'] is True
    snapshot = db.get(CatalogSnapshot, result['snapshot_id'])
    assert snapshot.id > intervening.id and snapshot.source == 'ldxp'
    assert db.get(CollectorJob, job.id).status == 'published'


def test_cross_platform_collision_in_same_batch_is_rejected(runtime, tmp_path):
    from collector_jobs import validate_batch_identity
    from publish_catalog import PreparedSource, SourceSpec
    db, _ = runtime
    files = []
    for index, platform in enumerate(('ldxp', 'merchant_json')):
        path = tmp_path / str(index)
        path.write_text(json.dumps({'token': 'same', 'source_platform': platform}) + '\n')
        files.append(PreparedSource(SourceSpec('ldxp', 'ignored'), path))
    with pytest.raises(ValueError, match='conflicting shop ownership'):
        validate_batch_identity(db, files)


def test_legacy_approval_migration_is_idempotent_and_preserves_disabled_sources(runtime, monkeypatch):
    from collector_jobs import import_legacy_approvals
    from app.models import SourceIntake
    db, directory = runtime
    legacy = directory / 'legacy.db'
    legacy.touch()
    monkeypatch.setattr('collector_jobs.approved_dujiao_sources', lambda path: ['https://approved.example', 'https://disabled.example'])
    db.add(SourceIntake(source_type='dujiao_next', detected_platform='dujiao_next', source_key='https://disabled.example',
                        source_url='https://disabled.example', contact_email='', status='disabled'))
    db.commit()
    config = directory / 'merchant.json'
    config.write_text('["https://merchant.example/feed"]')
    assert import_legacy_approvals(db, legacy, config)['imported_approvals'] == 2
    assert import_legacy_approvals(db, legacy, config)['imported_approvals'] == 0
    result = enqueue(db, 'scan', 'test')
    job = db.get(CollectorJob, result['job_id'])
    assert len(job.sources) == 2 and all(source['connector'] != 'ldxp' for source in job.sources)
    assert all(spec['intake_ids'] for spec in job.sources if spec['connector'] != 'ldxp')
    assert not any('disabled.example' in spec['source'] for spec in job.sources)


def test_onboarding_outage_does_not_hold_catalog_lane(runtime, monkeypatch):
    db, directory = runtime
    job = write_job_bundle(db, directory, ldxp_record())
    monkeypatch.setattr('collector_jobs.finish_onboarding', lambda *args: [{'error':'temporary API outage'}])
    assert publish_ready(db, directory, release='test')['published']
    assert job.error == 'onboarding_pending'
    assert enqueue(db, 'scan', 'test')['created']


def test_recover_committed_snapshot_reconstructs_price_drop_from_baseline(runtime, monkeypatch):
    import export_alerts
    db, directory = runtime
    first = write_job_bundle(db, directory, ldxp_record())
    publish_ready(db, directory, release='test')
    second = write_job_bundle(db, directory, {**ldxp_record(), 'listed_price':'70'})
    original = export_alerts.export_snapshot_alerts
    def fail(*args, **kwargs):
        raise OSError('report volume interrupted after snapshot commit')
    monkeypatch.setattr(export_alerts, 'export_snapshot_alerts', fail)
    with pytest.raises(Exception, match='export'):
        publish_ready(db, directory, release='test')
    monkeypatch.setattr(export_alerts, 'export_snapshot_alerts', original)
    assert publish_ready(db, directory, release='test')['recovered_snapshot'] == second.published_snapshot_id
    report = json.loads((directory / 'public' / 'alerts-latest.json').read_text(encoding='utf-8'))
    assert len(report['drops']) == 1


def test_onboarding_retry_uses_saved_counts_after_a_new_snapshot(runtime, monkeypatch):
    from collector_jobs import retry_onboarding
    from app.models import SourceIntake
    db, directory = runtime
    intake = SourceIntake(source_type='ldxp', source_key='test-shop', source_url='https://wzyp.cn/shop/test-shop',
                          contact_email='', status='validated', attempt_count=1)
    db.add(intake)
    db.commit()
    calls = []
    fail = [True]
    def onboard(counts, attempts, **kwargs):
        if counts:
            calls.append(dict(counts))
        return [{'error':'temporary outage'}] if counts and fail[0] else []
    monkeypatch.setattr('ldxp_intake.onboard_published_intakes', onboard)
    first = write_job_bundle(db, directory, {**ldxp_record(), 'intake_id':intake.id, 'intake_attempt_count':1})
    publish_ready(db, directory, release='test')
    write_job_bundle(db, directory, ldxp_record())
    publish_ready(db, directory, release='test')
    first.updated_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    db.commit()
    fail[0] = False
    retry_onboarding(db, directory)
    assert calls == [{intake.id:1}, {intake.id:1}]
    assert first.error == ''


def test_publish_ready_runs_standalone_kmdian_for_pending_intake_and_respects_cooldown(runtime, monkeypatch):
    from app.models import SourceIntake
    db, directory = runtime
    monkeypatch.setenv("KMDIAN_API_KEY", "test-kmdian-key")
    monkeypatch.setenv("KMDIAN_STANDALONE_COOLDOWN_SECONDS", "120")
    monkeypatch.setenv("KMDIAN_STANDALONE_INTERVAL_SECONDS", "3600")
    calls = []
    def fake_kmdian(_source):
        calls.append(1)
        return iter([{
            **ldxp_record(),
            "token": "kmdian-C6KLK19",
            "source_platform": "kmdian",
            "shop_name": "小A店铺",
            "shop_url": "https://www.kmdian.com/shop/C6KLK19",
            "product_url": "https://www.kmdian.com/item/P1",
            "product_key": "kmdian:P1",
        }])
    monkeypatch.setitem(CONNECTORS, "kmdian", fake_kmdian)
    # No pending intake and no previous scan -> does not run unnecessarily.
    assert publish_ready(db, directory, release="test") == {"published": False, "reason": "no collected job"}
    assert calls == []

    # Pending kmdian intake submitted -> triggers standalone kmdian publish even with no Oracle job.
    intake = SourceIntake(
        source_type="kmdian",
        detected_platform="unknown",
        source_key="https://www.kmdian.com/shop/C6KLK19",
        source_url="https://www.kmdian.com/shop/C6KLK19",
        contact_email="",
        status="submitted",
    )
    db.add(intake)
    db.commit()

    first = publish_ready(db, directory, release="test")
    assert first["published"] is True and first["standalone_kmdian"] is True
    assert len(calls) == 1
    db.refresh(intake)
    assert intake.status == "published"

    # Absent intake stays submitted, but second tick within cooldown does not spin-loop.
    absent = SourceIntake(
        source_type="kmdian",
        detected_platform="unknown",
        source_key="https://www.kmdian.com/shop/MISSING",
        source_url="https://www.kmdian.com/shop/MISSING",
        contact_email="",
        status="submitted",
    )
    db.add(absent)
    db.commit()
    assert publish_ready(db, directory, release="test") == {"published": False, "reason": "no collected job"}
    assert len(calls) == 1


def test_partial_scan_may_cross_intervening_kmdian_snapshot_only_when_kmdian_is_included(runtime, monkeypatch):
    from app.models import SourceIntake
    from common import Offer, Shop
    from connectors import kmdian
    from publish_catalog import SourceImportError, _publish_prepared_sources
    from common import utcnow
    db, directory = runtime
    monkeypatch.setenv("KMDIAN_API_KEY", "test-kmdian-key")

    def fake_kmdian(_source):
        return iter([{
            **ldxp_record(),
            "token": "kmdian-S1",
            "source_platform": "kmdian",
            "shop_name": "KMDian Shop",
            "shop_url": "https://www.kmdian.com/shop/S1",
            "product_url": "https://www.kmdian.com/item/KM1",
            "product_key": "kmdian:KM1",
            "listed_price": "90",
        }])

    monkeypatch.setitem(CONNECTORS, "kmdian", fake_kmdian)
    # Seed initial snapshot with LDXP + approved 16688 intake.
    db.add(SourceIntake(source_type='16688', detected_platform='16688',
                        source_key='https://www.16688.store/shop/S1', source_url='https://www.16688.store/shop/S1',
                        contact_email='', status='approved'))
    db.commit()
    initial = write_job_bundle(db, directory, ldxp_record())
    publish_ready(db, directory, release='test')
    monkeypatch.setenv("COLLECTOR_LDXP_ENABLED", "false")

    # Enqueue a non-LDXP scan job before standalone kmdian publishes an intervening snapshot.
    scan_job = db.get(CollectorJob, enqueue(db, 'scan', 'test')['job_id'])
    assert scan_job.baseline_snapshot_id == initial.published_snapshot_id

    # Publish an intervening standalone kmdian snapshot while the 16688 scan is in flight.
    db.add(SourceIntake(source_type='kmdian', detected_platform='unknown',
                        source_key='https://www.kmdian.com/shop/S1', source_url='https://www.kmdian.com/shop/S1',
                        contact_email='', status='submitted'))
    db.commit()
    kmdian_pub = publish_ready(db, directory, release='test')
    assert kmdian_pub['standalone_kmdian'] is True

    # Now finish the 16688 scan job and publish; it must cleanly cross the intervening kmdian snapshot.
    rec_16688 = {**ldxp_record(), 'token': '16688-S1', 'source_platform': '16688',
                 'shop_url': 'https://www.16688.store/shop/S1',
                 'product_url': 'https://www.16688.store/goods/G1', 'product_key': '16688:G1', 'listed_price': '60'}
    scan_job.status, scan_job.result_file = 'collected', scan_job.id + '-scan.gz'
    (directory / scan_job.result_file).write_bytes(gzip.compress(('\n'.join(json.dumps(row) for row in [
        {'type': 'header', 'schema': SCHEMA, 'job_id': scan_job.id},
        {'type': 'source', 'index': 0, **scan_job.sources[0]},
        {'type': 'record', 'record': rec_16688},
        {'type': 'end', 'status': 'ok', 'count': 1},
        {'type': 'complete', 'sources': 1},
    ]) + '\n').encode()))
    db.commit()
    published = publish_ready(db, directory, release='test')
    assert published['published'] is True
    platforms = set(db.scalars(select(Shop.platform).join(Offer, Offer.shop_id == Shop.id).where(
        Offer.snapshot_id == published['snapshot_id'])))
    assert platforms == {'ldxp', '16688', 'kmdian'}

    # Counterexample: when a publication does NOT include kmdian, crossing an intervening kmdian snapshot is rejected.
    baseline = published['snapshot_id']
    extra_kmdian = CatalogSnapshot(source='kmdian', published_at=utcnow())
    db.add(extra_kmdian)
    db.commit()
    with pytest.raises(SourceImportError, match='catalog changed'):
        _publish_prepared_sources(db, [], [], expected_snapshot_id=baseline, expected_intakes={},
                                  source_label='test', carry_forward_current=False, dry_run=False,
                                  started_at=utcnow(), preserve_local_ldxp=True)


def test_staging_conflict_retries_the_same_artifact_without_collecting_again(runtime, monkeypatch):
    import collector_jobs
    from offer_staging import StagedCatalogConflict
    from common import Offer

    db, directory = runtime
    job = write_job_bundle(db, directory, {**ldxp_record(), "listed_price": "28", "stock_count": 6})
    job.attempts, job.result_summary = 3, {"count": 1}
    db.commit()
    artifact = job.result_file
    def conflict(*args, **kwargs):
        raise StagedCatalogConflict("concurrent edit")
    with monkeypatch.context() as patch:
        patch.setattr(collector_jobs, "_publish_prepared_sources", conflict)
        outcome = publish_ready(db, directory, release="test")
    assert outcome["deferred"] and outcome["retry"] == 1
    db.refresh(job)
    assert (job.status, job.active_lane, job.result_file, job.attempts) == ("collected", "ldxp", artifact, 3)
    assert job.result_summary["count"] == job.result_summary["publication_conflict_retries"] == 1
    assert not db.scalar(select(CatalogSnapshot))
    assert publish_ready(db, directory, release="test")["deferred"]
    job.lease_expires_at = None
    db.commit()
    assert publish_ready(db, directory, release="test")["published"]
    assert db.scalar(select(Offer)).stock_count == 6
    assert db.query(CatalogSnapshot).count() == 1
    assert not publish_ready(db, directory, release="test")["published"]


def test_repeated_staging_conflicts_release_the_lane_at_the_limit(runtime, monkeypatch):
    import collector_jobs
    from offer_staging import StagedCatalogConflict

    db, directory = runtime
    job = write_job_bundle(db, directory, ldxp_record())
    def conflict(*args, **kwargs):
        raise StagedCatalogConflict("concurrent edit")
    monkeypatch.setattr(collector_jobs, "_publish_prepared_sources", conflict)
    for _ in range(collector_jobs.MAX_PUBLICATION_CONFLICT_RETRIES):
        assert publish_ready(db, directory, release="test")["deferred"]
        db.refresh(job)
        assert job.lease_expires_at is not None
        job.lease_expires_at = None
        db.commit()
    with pytest.raises(StagedCatalogConflict):
        publish_ready(db, directory, release="test")
    db.refresh(job)
    assert job.status == "failed" and job.active_lane is None
    assert enqueue(db, "inventory", "test")["created"]


def test_old_bundle_cannot_undo_a_newer_inventory_observation(runtime):
    from common import Offer, OfferHistory
    db, directory = runtime
    now = datetime.now(timezone.utc)
    write_job_bundle(db, directory, {**ldxp_record(), "stock_count": 20, "listed_price": "23.50",
                                     "observed_at": now.isoformat()})
    publish_ready(db, directory, release="test")
    write_job_bundle(db, directory, {**ldxp_record(), "stock_count": 0, "product_status": "缺货",
                                     "listed_price": "22", "observed_at": (now - timedelta(hours=2)).isoformat()})
    result = publish_ready(db, directory, release="test")
    current = db.scalar(select(Offer).where(Offer.snapshot_id == result["snapshot_id"]))
    assert (current.stock_count, current.stock_status, float(current.price)) == (20, "in_stock", 23.5)
    assert db.query(OfferHistory).count() == 1


def test_inventory_can_pass_an_older_waiting_catalog_scan(runtime):
    db, directory = runtime
    scan = CollectorJob(id=str(uuid4()), kind="scan", status="collected", release="test",
                        active_lane="catalog", created_at=datetime.now(timezone.utc) - timedelta(minutes=45))
    db.add(scan)
    db.commit()
    inventory = write_job_bundle(db, directory, ldxp_record())
    assert publish_ready(db, directory, release="test")["job_id"] == inventory.id
    db.refresh(scan)
    assert scan.status == "collected"


def test_publish_ready_defers_instead_of_failing_when_publication_lock_busy(runtime, monkeypatch):
    import collector_jobs
    from common import ImportLockUnavailable

    db, directory = runtime
    job = write_job_bundle(db, directory, ldxp_record())

    def raise_lock_busy(*args, **kwargs):
        raise ImportLockUnavailable("another catalog import is already running")

    monkeypatch.setattr(collector_jobs, "_publish_prepared_sources", raise_lock_busy)
    outcome = publish_ready(db, directory, release='test')
    assert outcome["deferred"] is True
    refreshed = db.get(CollectorJob, job.id)
    assert refreshed.status == "collected"
    assert refreshed.active_lane == "ldxp"
    assert refreshed.error == ""

