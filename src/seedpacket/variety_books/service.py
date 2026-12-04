import json
import sqlite3
from typing import Any, Dict, List, Sequence

from seedpacket.variety_books.contracts import SeedBatchCatalogItem, SeedBatchEditionRecord, SeedBatchStageSummary
from seedpacket.variety_books.seed_editions import (
    sed_deserialize_catalog,
    sed_serialize_catalog,
    sed_validate_stage_rows,
)


class SeedBatchCatalogConflictError(RuntimeError):
    pass


class SeedBatchCatalogService:
    def __init__(self, sed_conn: sqlite3.Connection) -> None:
        self._sed_conn = sed_conn

    def current_sed_cat_gen(self) -> int:
        sed_row = self._sed_conn.execute(
            "SELECT sed_generation FROM sed_edition_ledger WHERE sed_domain_slot = ?",
            ("catalog",),
        ).fetchone()
        return int(sed_row[0]) if sed_row else 1

    def list_sed_items(self) -> List[SeedBatchCatalogItem]:
        sed_rows = self._sed_conn.execute(
            "SELECT seed_id, variety_title, crop_family, variety_code, variety_tags_json, germination_rate, "
            "sed_base_score, variety_exp_pos, variety_is_new, sed_win_start, sed_win_end, variety_meta_json "
            "FROM sed_active_varieties ORDER BY seed_id ASC"
        ).fetchall()
        return [
            SeedBatchCatalogItem(
                seed_id=r[0],
                variety_title=r[1],
                crop_family=r[2],
                variety_code=r[3],
                sed_tags=tuple(json.loads(r[4])),
                germination_rate=float(r[5]),
                sed_base_score=float(r[6]),
                variety_exp_pos=int(r[7]),
                variety_is_new=bool(r[8]),
                sed_win_start=r[9],
                sed_win_end=r[10],
                sed_meta=json.loads(r[11]),
            )
            for r in sed_rows
        ]

    def stage_sed_batch(self, sed_batch_id: str, sed_rows: Sequence[Dict[str, Any]], sed_at: str) -> SeedBatchStageSummary:
        sed_bid = sed_batch_id.strip()
        if not sed_bid:
            raise ValueError("SED_EMPTY_BATCH_ID")
        sed_ok, sed_bad = sed_validate_stage_rows(sed_rows)
        with self._sed_conn:
            self._sed_conn.execute("DELETE FROM sed_staged_varieties WHERE sed_batch_id = ?", (sed_bid,))
            for crop_pack in sed_ok:
                self._sed_conn.execute(
                    "INSERT INTO sed_staged_varieties (sed_batch_id, seed_id, sed_snapshot_json, sed_updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (sed_bid, crop_pack.seed_id, json.dumps(crop_pack.serialize_sed_item(), ensure_ascii=False), sed_at),
                )
        return SeedBatchStageSummary(sed_batch_id=sed_bid, sed_accepted_n=len(sed_ok), sed_rejected_rows=tuple(sed_bad))

    def _save_sed_snapshot(self, sed_gen: int, sed_act: str, sed_at: str) -> SeedBatchEditionRecord:
        sed_cur = self.list_sed_items()
        sed_blob = sed_serialize_catalog(sed_cur)
        self._sed_conn.execute(
            "INSERT OR REPLACE INTO sed_catalog_snapshots (sed_generation, sed_source_action, sed_updated_at, sed_snapshot_json) "
            "VALUES (?, ?, ?, ?)",
            (sed_gen, sed_act, sed_at, sed_blob),
        )
        return SeedBatchEditionRecord(sed_generation=sed_gen, sed_item_n=len(sed_cur), sed_source_action=sed_act, sed_pub_at=sed_at)

    def _upsert_sed_row(self, crop_pack: SeedBatchCatalogItem) -> None:
        self._sed_conn.execute(
            "INSERT INTO sed_active_varieties "
            "(seed_id, variety_title, crop_family, variety_code, variety_tags_json, germination_rate, "
            "sed_base_score, variety_exp_pos, variety_is_new, sed_win_start, sed_win_end, variety_meta_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(seed_id) DO UPDATE SET "
            "variety_title=excluded.variety_title, crop_family=excluded.crop_family, variety_code=excluded.variety_code, "
            "variety_tags_json=excluded.variety_tags_json, germination_rate=excluded.germination_rate, "
            "sed_base_score=excluded.sed_base_score, variety_exp_pos=excluded.variety_exp_pos, "
            "variety_is_new=excluded.variety_is_new, sed_win_start=excluded.sed_win_start, "
            "sed_win_end=excluded.sed_win_end, variety_meta_json=excluded.variety_meta_json",
            (
                crop_pack.seed_id,
                crop_pack.variety_title,
                crop_pack.crop_family,
                crop_pack.variety_code,
                json.dumps(list(crop_pack.sed_tags), ensure_ascii=False),
                crop_pack.germination_rate,
                crop_pack.sed_base_score,
                crop_pack.variety_exp_pos,
                1 if crop_pack.variety_is_new else 0,
                crop_pack.sed_win_start,
                crop_pack.sed_win_end,
                json.dumps(crop_pack.sed_meta, ensure_ascii=False),
            ),
        )

    def publish_sed_batch(self, sed_batch_id: str, sed_exp_gen: int, sed_at: str) -> SeedBatchEditionRecord:
        sed_live = self.current_sed_cat_gen()
        if int(sed_exp_gen) != sed_live:
            raise SeedBatchCatalogConflictError(f"SED_STALE_GENERATION: expected={sed_exp_gen} live={sed_live}")
        sed_staged = self._sed_conn.execute(
            "SELECT sed_snapshot_json FROM sed_staged_varieties WHERE sed_batch_id = ? ORDER BY seed_id ASC",
            (sed_batch_id,),
        ).fetchall()
        if not sed_staged:
            raise ValueError(f"SED_EMPTY_STAGE_BATCH: {sed_batch_id}")
        with self._sed_conn:
            sed_has = self._sed_conn.execute("SELECT 1 FROM sed_catalog_snapshots WHERE sed_generation = ?", (sed_live,)).fetchone()
            if sed_has is None:
                self._save_sed_snapshot(sed_live, "baseline", sed_at)
            for (sed_pstr,) in sed_staged:
                crop_pack = sed_deserialize_catalog("[" + sed_pstr + "]")[0]
                self._upsert_sed_row(crop_pack)
            self._sed_conn.execute("DELETE FROM sed_staged_varieties WHERE sed_batch_id = ?", (sed_batch_id,))
            sed_next = sed_live + 1
            self._sed_conn.execute(
                "UPDATE sed_edition_ledger SET sed_generation = ?, sed_updated_at = ? WHERE sed_domain_slot = ?",
                (sed_next, sed_at, "catalog"),
            )
            return self._save_sed_snapshot(sed_next, f"publish:{sed_batch_id}", sed_at)

    def restore_sed_generation(self, sed_target_gen: int, sed_exp_gen: int, sed_at: str) -> SeedBatchEditionRecord:
        sed_live = self.current_sed_cat_gen()
        if int(sed_exp_gen) != sed_live:
            raise SeedBatchCatalogConflictError(f"SED_STALE_GENERATION: expected={sed_exp_gen} live={sed_live}")
        sed_snap = self._sed_conn.execute(
            "SELECT sed_snapshot_json FROM sed_catalog_snapshots WHERE sed_generation = ?",
            (int(sed_target_gen),),
        ).fetchone()
        if sed_snap is None:
            raise ValueError(f"SED_UNKNOWN_SNAPSHOT: {sed_target_gen}")
        crop_packs = sed_deserialize_catalog(sed_snap[0])
        with self._sed_conn:
            self._sed_conn.execute("DELETE FROM sed_active_varieties")
            for crop_pack in crop_packs:
                self._upsert_sed_row(crop_pack)
            sed_next = sed_live + 1
            self._sed_conn.execute(
                "UPDATE sed_edition_ledger SET sed_generation = ?, sed_updated_at = ? WHERE sed_domain_slot = ?",
                (sed_next, sed_at, "catalog"),
            )
            return self._save_sed_snapshot(sed_next, f"restore:{sed_target_gen}", sed_at)
