import sqlite3
from typing import Any, Dict, List, Sequence

from seedpacket.variety_books.contracts import SeedBatchCatalogItem
from seedpacket.soil_moisture_feed.contracts import SeedBatchSignalBundle, SeedBatchTelemetryPoint
from seedpacket.soil_moisture_feed.field_sensors import (
    sed_compute_srm_guardrail,
    sed_convert_to_canonical_unit,
    sed_resolve_point_in_time_signals,
)


class SeedBatchTelemetryService:
    def __init__(self, sed_conn: sqlite3.Connection) -> None:
        self._sed_conn = sed_conn

    def current_sed_tel_gen(self) -> int:
        sed_row = self._sed_conn.execute(
            "SELECT sed_generation FROM sed_edition_ledger WHERE sed_domain_slot = ?",
            ("telemetry",),
        ).fetchone()
        return int(sed_row[0]) if sed_row else 1

    def active_sed_schema(self) -> str:
        sed_row = self._sed_conn.execute(
            "SELECT sed_state_json FROM sed_runtime_state WHERE sed_state_key = ?",
            ("sed_telemetry_schema",),
        ).fetchone()
        return str(sed_row[0]) if sed_row else "v2"

    def list_sed_points(self) -> List[SeedBatchTelemetryPoint]:
        sed_rows = self._sed_conn.execute(
            "SELECT seed_id, sed_obs_val, sed_obs_unit, sed_schema_ver, sed_sampled_at, sed_arrived_at, sed_exp_arm, sed_arm_impr, sed_arm_fail "
            "FROM sed_telemetry_feed ORDER BY sed_sampled_at ASC, sed_arrived_at ASC"
        ).fetchall()
        return [
            SeedBatchTelemetryPoint(
                seed_id=r[0],
                sed_obs_val=float(r[1]),
                sed_obs_unit=r[2],
                sed_schema_ver=r[3],
                sed_sampled_at=r[4],
                sed_arrived_at=r[5],
                sed_exp_arm=r[6],
                sed_arm_impr=int(r[7]),
                sed_arm_fail=int(r[8]),
            )
            for r in sed_rows
        ]

    def ingest_sed_point(self, sed_payload: Dict[str, Any], sed_at: str) -> Dict[str, Any]:
        sed_tid = str(sed_payload.get("seed_id", sed_payload.get("item_id", ""))).strip()
        sed_u = str(sed_payload.get("unit", "ratio")).strip()
        sed_sv = str(sed_payload.get("schema_ver", "v2")).strip()
        sed_sa = str(sed_payload.get("sampled_at", sed_at)).strip()
        sed_ia = str(sed_payload.get("ingested_at", sed_at)).strip()
        sed_rv = float(sed_payload.get("value", sed_payload.get("raw_value", 0.0)))
        sed_cv, sed_cu = sed_convert_to_canonical_unit(sed_rv, sed_u)
        sed_arm = str(sed_payload.get("arm", "")).strip()
        sed_exp = int(sed_payload.get("exposures", 0))
        sed_fl = int(sed_payload.get("failures", 0))
        if not sed_tid:
            raise ValueError("SED_MISSING_TELEMETRY_ID")
        with self._sed_conn:
            self._sed_conn.execute(
                "INSERT INTO sed_telemetry_feed "
                "(seed_id, sed_obs_val, sed_obs_unit, sed_schema_ver, sed_sampled_at, sed_arrived_at, sed_exp_arm, sed_arm_impr, sed_arm_fail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (sed_tid, sed_rv, sed_u, sed_sv, sed_sa, sed_ia, sed_arm, sed_exp, sed_fl),
            )
            self._sed_conn.execute(
                "INSERT INTO sed_runtime_state (sed_state_key, sed_state_json, sed_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(sed_state_key) DO UPDATE SET sed_state_json=excluded.sed_state_json, sed_updated_at=excluded.sed_updated_at",
                ("sed_telemetry_schema", sed_sv, sed_at),
            )
            self._sed_conn.execute(
                "UPDATE sed_edition_ledger SET sed_generation = sed_generation + 1, sed_updated_at = ? WHERE sed_domain_slot = ?",
                (sed_at, "telemetry"),
            )
        return {
            "seed_id": sed_tid,
            "canonical_value": sed_cv,
            "canonical_unit": sed_cu,
            "schema_ver": sed_sv,
            "telemetry_generation": self.current_sed_tel_gen(),
        }

    def resolve_sed_bundle(self, crop_packs: Sequence[SeedBatchCatalogItem], sed_at: str) -> SeedBatchSignalBundle:
        sed_readings = self.list_sed_points()
        sed_res = sed_resolve_point_in_time_signals(crop_packs, sed_readings, sed_at)
        sed_grd = sed_compute_srm_guardrail(sed_readings, sed_at)
        return SeedBatchSignalBundle(
            sed_tel_gen=self.current_sed_tel_gen(),
            sed_active_schema=self.active_sed_schema(),
            sed_signals=sed_res,
            sed_guardrail=sed_grd,
        )
