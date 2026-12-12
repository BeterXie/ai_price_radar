from sqlalchemy import create_engine, inspect, text

from scripts.migrate_relay_pelican_v33 import migrate


def test_migrate_relay_pelican_v33_is_idempotent(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'pelican_v33.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE relay_stations (id INTEGER PRIMARY KEY, monitor_revision INTEGER NOT NULL DEFAULT 1)"))
        conn.execute(text("INSERT INTO relay_stations (id, monitor_revision) VALUES (1, 2)"))

    migrate(engine)
    migrate(engine)

    with engine.begin() as conn:
        inspector = inspect(conn)
        station_cols = {c["name"] for c in inspector.get_columns("relay_stations")}
        assert "next_pelican_at" in station_cols
        assert "relay_pelican_results" in inspector.get_table_names()
        pelican_cols = {c["name"] for c in inspector.get_columns("relay_pelican_results")}
        assert {
            "id", "station_id", "revision", "checked_at", "status", "http_status",
            "latency_ms", "first_token_ms", "probe_model", "prompt", "response_html", "error_code",
        }.issubset(pelican_cols)
        conn.execute(text(
            "INSERT INTO relay_pelican_results (station_id, revision, checked_at, status, latency_ms, probe_model, prompt, response_html) "
            "VALUES (1, 2, CURRENT_TIMESTAMP, 'healthy', 1200, 'gpt-6-astra', 'draw', '<!doctype html><svg></svg>')"
        ))
        assert conn.scalar(text("SELECT COUNT(*) FROM relay_pelican_results")) == 1
    engine.dispose()
