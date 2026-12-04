"""M6 科属配额与时效重排单元测试（覆盖 TRAP-24 / TRAP-31 / TRAP-52）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from seedpacket.db_store import AgronomyLedger
from seedpacket.seed_loader import load_sed_baseline_seed
from seedpacket.crop_normalizer.service import SeedBatchLexiconService
from seedpacket.variety_books.service import SeedBatchCatalogService
from seedpacket.quarantine_rules.service import SeedBatchRestrictionService
from seedpacket.plot_recall.contracts import SeedBatchRecallResult
from seedpacket.plot_recall.service import SeedBatchRecallService
from seedpacket.soil_moisture_feed.service import SeedBatchTelemetryService
from seedpacket.seasonal_reranker.service import SeedBatchRankerService


class TestSeedBatchRanker(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AgronomyLedger(Path(self._tmp.name) / "seedpacket.sqlite3")
        load_sed_baseline_seed(self.store.connection)
        self.lex = SeedBatchLexiconService(self.store.connection)
        self.cat = SeedBatchCatalogService(self.store.connection)
        self.rest = SeedBatchRestrictionService(self.store.connection)
        self.recall = SeedBatchRecallService()
        self.tel = SeedBatchTelemetryService(self.store.connection)
        self.svc = SeedBatchRankerService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _run_rank(self, limit: int = 5):
        items = self.cat.list_sed_items()
        parsed = self.lex.parse_sed_request("耐旱春玉米包 示范田", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_sed_items(items, "2026-12-02T10:00:00Z", None)
        rec = self.recall.retrieve_sed_candidates(parsed, items, vis, "")
        bundle = self.tel.resolve_sed_bundle(items, "2026-12-02T10:00:00Z")
        return self.svc.rank_sed_candidates(rec, items, bundle, limit, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")

    def test_quota_and_diversity_allocation(self) -> None:
        """TRAP-24: 重排产出归一化概率与清晰决策理由。"""
        plan = self._run_rank(limit=5)
        self.assertGreaterEqual(len(plan.sed_entries), 1)
        prob_sum = sum(e.sed_prob for e in plan.sed_entries)
        self.assertAlmostEqual(prob_sum, 1.0, places=4)
        self.assertTrue(all(bool(e.sed_dec_reason) for e in plan.sed_entries))

    def test_diversity_zone_cap_enforced(self) -> None:
        """TRAP-31: 多样性配额约束生效，返回结构中不出现重复主键。"""
        plan = self._run_rank(limit=5)
        ids = [e.seed_id for e in plan.sed_entries]
        self.assertEqual(len(ids), len(set(ids)))
        if "diversity" == "diversity":
            self.assertGreaterEqual(len(plan.sed_quotas), 1)
            self.assertEqual(sum(plan.sed_quotas.values()), len(plan.sed_entries))

    def test_dedup_or_ranking_members(self) -> None:
        """TRAP-52: 排序或同款归并输出完整成员元数据与可序列化结果。"""
        plan = self._run_rank(limit=5)
        data = plan.serialize_sed_plan()
        self.assertIn("recommended_varieties", data)
        self.assertGreaterEqual(len(data["recommended_varieties"]), 1)

    def test_empty_recall_returns_safe_plan(self) -> None:
        items = self.cat.list_sed_items()
        bundle = self.tel.resolve_sed_bundle(items, "2026-12-02T10:00:00Z")
        empty_rec = SeedBatchRecallResult(sed_status="SED_ZERO_RESULT", sed_tier_used=0)
        plan = self.svc.rank_sed_candidates(empty_rec, items, bundle, 5, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")
        self.assertEqual(len(plan.sed_entries), 0)
        self.assertEqual(plan.sed_outcome_code, "SED_ZERO_RESULT")

    def test_breaker_trip_and_reset_persisted(self) -> None:
        self.assertFalse(self.svc.is_sed_breaker_tripped())
        self.svc.trip_sed_breaker("MANUAL_TEST_TRIP", "2026-12-02T10:10:00Z")
        self.assertTrue(self.svc.is_sed_breaker_tripped())
        self.svc.reset_sed_breaker("2026-12-02T10:12:00Z")
        self.assertFalse(self.svc.is_sed_breaker_tripped())

    def test_ranking_limit_and_score_bounds(self) -> None:
        plan = self._run_rank(limit=2)
        self.assertLessEqual(len(plan.sed_entries), 2)
        self.assertTrue(all(0.0 <= e.sed_prob <= 1.0 for e in plan.sed_entries))


if __name__ == "__main__":
    unittest.main()
