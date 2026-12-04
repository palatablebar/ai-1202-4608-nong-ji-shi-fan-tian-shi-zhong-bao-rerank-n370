"""M3 检疫禁播与播期窗控制单元测试（覆盖 TRAP-19 / TRAP-43）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from seedpacket.db_store import AgronomyLedger
from seedpacket.seed_loader import load_sed_baseline_seed
from seedpacket.variety_books.service import SeedBatchCatalogService
from seedpacket.quarantine_rules.service import SeedBatchRestrictionService


class TestSeedBatchRestriction(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AgronomyLedger(Path(self._tmp.name) / "seedpacket.sqlite3")
        load_sed_baseline_seed(self.store.connection)
        self.cat = SeedBatchCatalogService(self.store.connection)
        self.svc = SeedBatchRestrictionService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_half_open_window_boundary(self) -> None:
        """TRAP-19: 左闭右开有效窗 [start, end) 在起点生效、终点精确释放。"""
        self.svc.set_sed_restriction(
            {
                "item_id": "SED-801",
                "reason": "SED_WINDOW_TEST",
                "win_start": "2026-12-02T11:00:00Z",
                "win_end": "2026-12-02T12:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:50:00Z",
        )
        items = self.cat.list_sed_items()
        vis_start = self.svc.evaluate_sed_items(items, "2026-12-02T11:00:00Z", None)
        vis_end = self.svc.evaluate_sed_items(items, "2026-12-02T12:00:00Z", None)
        self.assertNotIn("SED-801", vis_start.sed_visible_ids)
        self.assertIn("SED-801", vis_end.sed_visible_ids)

    def test_restriction_survives_catalog_restore(self) -> None:
        """TRAP-43: 独立禁售约束不随目录回滚至旧世代而复活已禁售项。"""
        valid_rows = [{'item_id': 'SED-807', 'title': '耐旱春播谷子试种包 禾本科M3', 'zone': '谷子科组', 'code': 'ML-DRT-03', 'tags': ['耐旱', '春播', '示范田', '谷子'], 'base_metric': 0.91, 'base_score': 0.88, 'exposure_pos': 3, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-04-01T00:00:00Z'}]
        self.cat.stage_sed_batch("b-r1", valid_rows, "2026-12-02T11:00:00Z")
        self.cat.publish_sed_batch("b-r1", 1, "2026-12-02T11:05:00Z")
        self.svc.set_sed_restriction(
            {
                "item_id": "SED-801",
                "reason": "SED_PERSISTENT_HOLD",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:06:00Z",
        )
        self.cat.restore_sed_generation(1, 2, "2026-12-02T11:07:00Z")
        vis = self.svc.evaluate_sed_items(self.cat.list_sed_items(), "2026-12-02T11:08:00Z", None)
        self.assertNotIn("SED-801", vis.sed_visible_ids)
        self.assertNotIn("SED-805", vis.sed_visible_ids)

    def test_set_restriction_increments_generation(self) -> None:
        g0 = self.svc.current_sed_rest_gen()
        res = self.svc.set_sed_restriction(
            {
                "item_id": "SED-801",
                "reason": "SED_TEMP_BLOCK",
                "win_start": "2026-02-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:00:00Z",
        )
        self.assertEqual(res["restriction_generation"], g0 + 1)

    def test_release_restriction_restores_visibility(self) -> None:
        self.svc.set_sed_restriction(
            {
                "item_id": "SED-805",
                "reason": "SED_RELEASED",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": False,
            },
            "2026-12-02T10:00:00Z",
        )
        vis = self.svc.evaluate_sed_items(self.cat.list_sed_items(), "2026-12-02T10:10:00Z", None)
        self.assertIn("SED-805", vis.sed_visible_ids)

    def test_grant_expiry_and_revocation(self) -> None:
        self.svc.upsert_sed_grant(
            {
                "user_id": "auditor-temp",
                "tenant": "default",
                "role": "reviewer",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "revoked": True,
            },
            "2026-12-02T10:00:00Z",
        )
        grant = self.svc.get_sed_grant("auditor-temp")
        self.assertIsNotNone(grant)
        vis = self.svc.evaluate_sed_items(self.cat.list_sed_items(), "2026-12-02T10:05:00Z", "auditor-temp")
        self.assertTrue(vis.sed_all_masked)
        self.assertEqual(len(vis.sed_visible_ids), 0)

    def test_invalid_restriction_window_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.set_sed_restriction(
                {
                    "item_id": "SED-801",
                    "win_start": "2026-12-10T00:00:00Z",
                    "win_end": "2026-12-01T00:00:00Z",
                },
                "2026-12-02T10:00:00Z",
            )


if __name__ == "__main__":
    unittest.main()
