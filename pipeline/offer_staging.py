from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session


class StagedCatalogConflict(RuntimeError):
    """A concurrent catalog decision must survive instead of being overwritten."""


def _relation(db: Session, name: str) -> tuple[str, tuple[str, ...]]:
    relation = db.scalar(text(
        "SELECT format('%I.%I', n.nspname, c.relname) "
        "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE c.oid=to_regclass(:name)"
    ), {"name": name})
    if not relation:
        raise RuntimeError(f"catalog table missing: {name}")
    columns = tuple(db.scalars(text(
        "SELECT attname FROM pg_attribute "
        "WHERE attrelid=CAST(:relation AS regclass) AND attnum>0 AND NOT attisdropped "
        "ORDER BY attnum"
    ), {"relation": relation}))
    return relation, columns


@dataclass(frozen=True, slots=True)
class OfferStaging:
    offers: str
    history: str
    offer_columns: tuple[str, ...]
    history_columns: tuple[str, ...]

    def apply(self, db: Session) -> None:
        """Merge only at the end; never copy the independently changing click count."""
        db.flush()
        db.execute(text("ANALYZE pg_temp.offers"))
        db.execute(text("ANALYZE pg_temp._catalog_offer_baseline"))
        quote = db.get_bind().dialect.identifier_preparer.quote
        columns = ", ".join(quote(column) for column in self.offer_columns)
        selected = ", ".join(f"staged.{quote(column)}" for column in self.offer_columns)
        db.execute(text(
            f"INSERT INTO {self.offers} ({columns}) SELECT {selected} "
            "FROM pg_temp.offers staged LEFT JOIN pg_temp._catalog_offer_baseline baseline "
            "ON baseline.id=staged.id WHERE baseline.id IS NULL"
        ))
        # Most rows in a partial publication just move to the new snapshot.
        # Keep that write narrow so unrelated live stock or moderation changes
        # survive without rolling back the entire refresh.
        db.execute(text("""
            CREATE TEMP TABLE _catalog_offer_delta ON COMMIT DROP AS
            SELECT staged.id, staged.snapshot_id,
                   (baseline.catalog->>'snapshot_id')::bigint AS old_snapshot_id,
                   staged.snapshot_id IS NOT NULL AND
                   (to_jsonb(staged) - 'click_count' - 'updated_at' - 'snapshot_id')
                       = (baseline.catalog - 'snapshot_id') AS snapshot_only
            FROM pg_temp.offers staged
            JOIN pg_temp._catalog_offer_baseline baseline ON baseline.id=staged.id
            WHERE (to_jsonb(staged) - 'click_count' - 'updated_at') IS DISTINCT FROM baseline.catalog
        """))
        db.execute(text("ANALYZE pg_temp._catalog_offer_delta"))
        inherited, expected = db.execute(text(
            "SELECT count(*) FILTER (WHERE snapshot_only), count(*) FILTER (WHERE NOT snapshot_only) "
            "FROM pg_temp._catalog_offer_delta"
        )).one()
        if inherited:
            moved = db.execute(text(
                f"UPDATE {self.offers} live SET snapshot_id=delta.snapshot_id "
                "FROM pg_temp._catalog_offer_delta delta "
                "WHERE delta.snapshot_only AND live.id=delta.id "
                "AND live.snapshot_id IS NOT DISTINCT FROM delta.old_snapshot_id"
            ))
            if moved.rowcount != inherited:
                raise StagedCatalogConflict("inherited offer snapshot changed during local preparation; retry publication")
        if expected:
            live_obs_cols = {"price", "currency", "stock_count", "stock_status", "observed_at"}
            assignments = ", ".join(
                (
                    "updated_at=GREATEST(live.updated_at,staged.updated_at)"
                    if column == "updated_at"
                    else f"{quote(column)}=CASE WHEN live.observed_at > staged.observed_at THEN live.{quote(column)} ELSE staged.{quote(column)} END"
                    if column in live_obs_cols
                    else f"{quote(column)}=staged.{quote(column)}"
                )
                for column in self.offer_columns
                if column not in {"id", "raw_product_id", "shop_id", "created_at", "click_count"}
            )
            # Most rows merge in one statement. Only recheck the rows which
            # changed outside the observation columns while staging.
            non_obs_strip = (
                " - 'click_count' - 'updated_at'"
                " - 'price' - 'currency' - 'stock_count' - 'stock_status' - 'observed_at'"
            )
            conflicts = db.scalars(text(
                f"WITH merged AS (UPDATE {self.offers} live SET {assignments} "
                "FROM pg_temp.offers staged "
                "JOIN pg_temp._catalog_offer_baseline baseline ON baseline.id=staged.id "
                "JOIN pg_temp._catalog_offer_delta delta ON delta.id=staged.id "
                "WHERE live.id=staged.id AND NOT delta.snapshot_only "
                "AND ("
                "(to_jsonb(live) - 'click_count' - 'updated_at') = baseline.catalog "
                f"OR ((to_jsonb(live){non_obs_strip}) = (baseline.catalog{non_obs_strip}) "
                "AND live.observed_at > (baseline.catalog->>'observed_at')::timestamptz)"
                ") RETURNING live.id) "
                "SELECT d.id FROM pg_temp._catalog_offer_delta d LEFT JOIN merged ON merged.id=d.id "
                "WHERE NOT d.snapshot_only AND merged.id IS NULL"
            )).all()
            if conflicts:
                self._preserve_catalog_edits(db, conflicts)
        history_columns = ", ".join(quote(column) for column in self.history_columns)
        db.execute(text(
            f"INSERT INTO {self.history} ({history_columns}) "
            f"SELECT {history_columns} FROM pg_temp.offer_history"
        ))


    def _preserve_catalog_edits(self, db: Session, conflicts: list[int]) -> None:
        """Rebase observations onto reviewed offers. Never reinstate a removed identity."""
        review_fields = [
            "product_id", "tags", "risk_flags", "classification_confidence", "delivery_type",
            "is_comparable", "service_period", "warranty", "use_scenarios", "item_fingerprint",
            "active", "approved", "hidden_reason", "click_count", "updated_at",
        ]
        observations = ["observed_at", "price", "currency", "stock_count", "stock_status"]
        update_observation = ", ".join(
            f"{field} = CASE WHEN staged.observed_at > live.observed_at THEN staged.{field} ELSE live.{field} END"
            for field in observations
        )
        merged = set(db.scalars(text(f"""
            UPDATE {self.offers} AS live
               SET snapshot_id = staged.snapshot_id, updated_at = GREATEST(live.updated_at, staged.updated_at),
                   {update_observation}
              FROM pg_temp.offers AS staged
              JOIN pg_temp._catalog_offer_baseline AS baseline ON baseline.id = staged.id
              JOIN pg_temp._catalog_offer_delta AS delta ON delta.id = staged.id
             WHERE live.id = staged.id AND live.id = ANY(:ids)
               AND staged.snapshot_id IS NOT NULL AND staged.snapshot_id IS DISTINCT FROM delta.old_snapshot_id
               AND live.raw_product_id = staged.raw_product_id AND live.shop_id = staged.shop_id
               AND live.source_url = staged.source_url
               AND staged.active IS NOT DISTINCT FROM (baseline.catalog->>'active')::boolean
               AND staged.hidden_reason IS NOT DISTINCT FROM (baseline.catalog->>'hidden_reason')
               AND (to_jsonb(live) - CAST(:fields AS text[])) =
                   (baseline.catalog - CAST(:fields AS text[]))
             RETURNING live.id
        """), {"ids": conflicts, "fields": review_fields + observations}))
        unmatched = sorted(set(conflicts) - merged)
        if unmatched:
            raise StagedCatalogConflict(
                f"offer identity or snapshot changed during preparation, ids={unmatched[:8]}; retry publication"
            )


def prepare_offer_staging(db: Session) -> OfferStaging | None:
    """Keep row-by-row replay away from public offer rows until the final merge.

    Local temp tables share the transaction and source SAVEPOINTs, require no
    persistent schema changes, and disappear on either commit or rollback.
    """
    if db.get_bind().dialect.name != "postgresql":
        return None
    db.flush()
    offers, offer_columns = _relation(db, "offers")
    history, history_columns = _relation(db, "offer_history")
    path = db.scalar(text("SHOW search_path"))
    db.execute(text(
        f"CREATE TEMP TABLE offers (LIKE {offers} INCLUDING ALL) ON COMMIT DROP"
    ))
    db.execute(text(
        f"CREATE TEMP TABLE offer_history (LIKE {history} INCLUDING ALL) ON COMMIT DROP"
    ))
    db.execute(text(
        "CREATE TEMP TABLE _catalog_offer_baseline "
        "(id bigint PRIMARY KEY, catalog jsonb NOT NULL) ON COMMIT DROP"
    ))
    db.execute(text(
        "WITH staged AS ("
        f"INSERT INTO pg_temp.offers SELECT * FROM {offers} RETURNING *"
        ") INSERT INTO pg_temp._catalog_offer_baseline (id,catalog) "
        "SELECT id,to_jsonb(staged)-'click_count'-'updated_at' FROM staged"
    ))
    db.execute(text("SELECT set_config('search_path', :path, true)"),
               {"path": f"pg_temp, {path}"})
    # A caller may have loaded Offer objects before the temp tables existed.
    db.expire_all()
    return OfferStaging(offers, history, offer_columns, history_columns)
