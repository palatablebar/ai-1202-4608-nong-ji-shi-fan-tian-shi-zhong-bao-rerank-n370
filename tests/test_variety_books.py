"""M2 试种名录增量发布单元测试（覆盖 TRAP-05 / TRAP-23）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from seedpacket.db_store import AgronomyLedger
from seedpacket.seed_loader import load_sed_baseline_seed
from seedpacket.variety_books.service import SeedBatchCatalogConflictError, SeedBatchCatalogService


class TestSeedBatchCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AgronomyLedger(Path(self._tmp.name) / "seedpacket.sqlite3")
        load_sed_baseline_seed(self.store.connection)
        self.svc = SeedBatchCatalogService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_stage_isolates_dirty_rows(self) -> None:
        """TRAP-05: 暂存批次自动隔离缺编号或非法坏行，同时保留合法行且不改在线目录。"""
        before_ids = {it.seed_id for it in self.svc.list_sed_items()}
        rows = [{'item_id': 'SED-807', 'title': '耐旱春播谷子试种包 禾本科M3', 'zone': '谷子科组', 'code': 'ML-DRT-03', 'tags': ['耐旱', '春播', '示范田', '谷子'], 'base_metric': 0.91, 'base_score': 0.88, 'exposure_pos': 3, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-04-01T00:00:00Z'}, {'item_id': '', 'title': '缺检疫号种子行', 'zone': '豆科', 'code': '', 'tags': [], 'base_metric': -1.0, 'base_score': 0.1}]
        summary = self.svc.stage_sed_batch("batch-dirty-01", rows, "2026-12-02T11:00:00Z")
        self.assertEqual(summary.sed_accepted_n, 1)
        self.assertEqual(len(summary.sed_rejected_rows), 1)
        after_ids = {it.seed_id for it in self.svc.list_sed_items()}
        self.assertEqual(before_ids, after_ids)

    def test_optimistic_lock_and_monotonic_restore(self) -> None:
        """TRAP-23: 发布与回滚强制校验预期世代，回滚后目录世代继续单调递增。"""
        valid_rows = [{'item_id': 'SED-807', 'title': '耐旱春播谷子试种包 禾本科M3', 'zone': '谷子科组', 'code': 'ML-DRT-03', 'tags': ['耐旱', '春播', '示范田', '谷子'], 'base_metric': 0.91, 'base_score': 0.88, 'exposure_pos': 3, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-04-01T00:00:00Z'}]
        self.svc.stage_sed_batch("batch-v2", valid_rows, "2026-12-02T11:00:00Z")
        with self.assertRaises(SeedBatchCatalogConflictError):
            self.svc.publish_sed_batch("batch-v2", expected_gen := 99, "2026-12-02T11:01:00Z")
        pub = self.svc.publish_sed_batch("batch-v2", 1, "2026-12-02T11:02:00Z")
        self.assertEqual(pub.sed_generation, 2)
        with self.assertRaises(SeedBatchCatalogConflictError):
            self.svc.restore_sed_generation(1, 1, "2026-12-02T11:03:00Z")
        rest = self.svc.restore_sed_generation(1, 2, "2026-12-02T11:04:00Z")
        self.assertEqual(rest.sed_generation, 3)
        self.assertEqual(self.svc.current_sed_cat_gen(), 3)

    def test_publish_updates_active_catalog_and_snapshot(self) -> None:
        valid_rows = [{'item_id': 'SED-807', 'title': '耐旱春播谷子试种包 禾本科M3', 'zone': '谷子科组', 'code': 'ML-DRT-03', 'tags': ['耐旱', '春播', '示范田', '谷子'], 'base_metric': 0.91, 'base_score': 0.88, 'exposure_pos': 3, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-04-01T00:00:00Z'}]
        new_id = valid_rows[0]["item_id"]
        self.svc.stage_sed_batch("batch-live", valid_rows, "2026-12-02T11:00:00Z")
        ed = self.svc.publish_sed_batch("batch-live", 1, "2026-12-02T11:05:00Z")
        self.assertEqual(ed.sed_generation, 2)
        ids = {it.seed_id for it in self.svc.list_sed_items()}
        self.assertIn(new_id, ids)

    def test_publish_empty_batch_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.publish_sed_batch("non-existent-batch", 1, "2026-12-02T11:05:00Z")

    def test_restore_missing_generation_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.restore_sed_generation(999, 1, "2026-12-02T11:05:00Z")

    def test_stage_empty_batch_id_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.stage_sed_batch("   ", [], "2026-12-02T11:05:00Z")


if __name__ == "__main__":
    unittest.main()
