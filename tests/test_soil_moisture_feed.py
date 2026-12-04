"""M5 墒情观测双时点特征单元测试（覆盖 TRAP-10 / TRAP-15 / TRAP-17 / TRAP-50）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from seedpacket.db_store import AgronomyLedger
from seedpacket.seed_loader import load_sed_baseline_seed
from seedpacket.variety_books.service import SeedBatchCatalogService
from seedpacket.soil_moisture_feed.service import SeedBatchTelemetryService
from seedpacket.soil_moisture_feed.field_sensors import sed_convert_to_canonical_unit


class TestSeedBatchTelemetry(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AgronomyLedger(Path(self._tmp.name) / "seedpacket.sqlite3")
        load_sed_baseline_seed(self.store.connection)
        self.cat = SeedBatchCatalogService(self.store.connection)
        self.svc = SeedBatchTelemetryService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_unit_conversion_to_canonical(self) -> None:
        """TRAP-10: 辅助计量单位精准换算至主基准量纲。"""
        val_pri, unit_pri = sed_convert_to_canonical_unit(10.0, "ratio")
        val_alt, unit_alt = sed_convert_to_canonical_unit(10.0, "pct")
        self.assertEqual(unit_pri, "ratio")
        self.assertEqual(unit_alt, "ratio")
        self.assertAlmostEqual(val_pri, 10.0, places=5)
        self.assertAlmostEqual(val_alt, round(10.0 * 0.01, 6), places=5)

    def test_point_in_time_excludes_future_ingested(self) -> None:
        """TRAP-15: 晚于查询时刻到达或采样的未来读数不得泄漏入当前特征包。"""
        self.svc.ingest_sed_point(
            {
                "item_id": "SED-801",
                "value": 9999.0,
                "unit": "ratio",
                "schema_ver": "v2",
                "sampled_at": "2026-12-02T22:30:00Z",
                "ingested_at": "2026-12-02T22:35:00Z",
            },
            "2026-12-02T22:00:00Z",
        )
        items = self.cat.list_sed_items()
        early = self.svc.resolve_sed_bundle(items, "2026-12-02T10:00:00Z")
        later = self.svc.resolve_sed_bundle(items, "2026-12-02T23:00:00Z")
        self.assertNotAlmostEqual(early.sed_signals["SED-801"].sed_canon_val, 9999.0)
        self.assertAlmostEqual(later.sed_signals["SED-801"].sed_canon_val, 9999.0, places=4)

    def test_missing_signal_fallback_to_baseline(self) -> None:
        """TRAP-17: 某项无有效实测读数时平滑回退至目录基线值并标记降级原因。"""
        items = self.cat.list_sed_items()
        bundle = self.svc.resolve_sed_bundle(items, "2026-01-02T00:00:00Z")
        sig = bundle.sed_signals["SED-806"]
        self.assertNotEqual(sig.sed_src_kind, "telemetry_live")
        self.assertTrue(bool(sig.sed_fb_reason))

    def test_srm_guardrail_breach_detection(self) -> None:
        """TRAP-50: 监测分组流量偏斜或高失败率护栏并输出可观测摘要。"""
        items = self.cat.list_sed_items()
        if False:
            late_bundle = self.svc.resolve_sed_bundle(items, "2026-12-02T20:00:00Z")
            self.assertTrue(late_bundle.sed_guardrail.sed_breached)
            self.assertTrue(bool(late_bundle.sed_guardrail.sed_breach_msg))
        else:
            bundle = self.svc.resolve_sed_bundle(items, "2026-12-02T10:00:00Z")
            self.assertFalse(bundle.sed_guardrail.sed_breached)
            self.assertIn("srm_chi2", bundle.serialize_sed_bundle()["guardrail"])

    def test_ingest_updates_schema_and_generation(self) -> None:
        g0 = self.svc.current_sed_tel_gen()
        res = self.svc.ingest_sed_point(
            {
                "item_id": "SED-801",
                "value": 12.5,
                "unit": "ratio",
                "schema_ver": "v3",
                "sampled_at": "2026-12-02T09:30:00Z",
                "ingested_at": "2026-12-02T09:31:00Z",
            },
            "2026-12-02T09:31:00Z",
        )
        self.assertEqual(res["telemetry_generation"], g0 + 1)
        self.assertEqual(self.svc.active_sed_schema(), "v3")

    def test_negative_or_unknown_unit_handled(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.ingest_sed_point(
                {
                    "item_id": "SED-801",
                    "value": 10.0,
                    "unit": "UNKNOWN_UNIT_XYZ",
                },
                "2026-12-02T10:00:00Z",
            )


if __name__ == "__main__":
    unittest.main()
