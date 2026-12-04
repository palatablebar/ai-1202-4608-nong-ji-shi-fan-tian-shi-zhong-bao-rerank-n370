"""M7 试种申领回执审计单元测试（覆盖 TRAP-26 / TRAP-35 / TRAP-53）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from seedpacket.db_store import AgronomyLedger
from seedpacket.seed_loader import load_sed_baseline_seed
from seedpacket.crop_normalizer.service import SeedBatchLexiconService
from seedpacket.variety_books.service import SeedBatchCatalogService
from seedpacket.quarantine_rules.service import SeedBatchRestrictionService
from seedpacket.plot_recall.service import SeedBatchRecallService
from seedpacket.soil_moisture_feed.service import SeedBatchTelemetryService
from seedpacket.seasonal_reranker.service import SeedBatchRankerService
from seedpacket.trial_manifest.service import SeedBatchAuditService, SeedBatchStaleReceiptError


class TestSeedBatchAudit(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "seedpacket.sqlite3"
        self.store = AgronomyLedger(self.db_path)
        load_sed_baseline_seed(self.store.connection)
        self.lex = SeedBatchLexiconService(self.store.connection)
        self.cat = SeedBatchCatalogService(self.store.connection)
        self.rest = SeedBatchRestrictionService(self.store.connection)
        self.recall = SeedBatchRecallService()
        self.tel = SeedBatchTelemetryService(self.store.connection)
        self.ranker = SeedBatchRankerService(self.store.connection)
        self.svc = SeedBatchAuditService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _issue_sample(self, export_path: Path | None = None):
        items = self.cat.list_sed_items()
        parsed = self.lex.parse_sed_request("耐旱春玉米包 示范田", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_sed_items(items, "2026-12-02T10:00:00Z", None)
        rec = self.recall.retrieve_sed_candidates(parsed, items, vis, "")
        bundle = self.tel.resolve_sed_bundle(items, "2026-12-02T10:00:00Z")
        plan = self.ranker.rank_sed_candidates(rec, items, bundle, 5, "subj-audit", "layer_a", "2026-12-02T10:00:00Z")
        return self.svc.issue_sed_receipt(
            parsed, vis, plan, self.cat.current_sed_cat_gen(), bundle.sed_tel_gen, "2026-12-02T10:00:00Z", export_path
        )

    def test_atomic_receipt_export_and_reload(self) -> None:
        """TRAP-26: 原子 JSON 导出回执且重建数据库连接后可完整回读。"""
        out_file = Path(self._tmp.name) / "receipt_export.json"
        slip = self._issue_sample(export_path=out_file)
        self.assertTrue(out_file.is_file())
        exported = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(exported["receipt_id"], slip.sed_receipt_id)
        reopened = AgronomyLedger(self.db_path)
        try:
            reloaded = SeedBatchAuditService(reopened.connection).load_sed_receipt(slip.sed_receipt_id)
            self.assertIsNotNone(reloaded)
            self.assertEqual(reloaded.sed_edition_digest, slip.sed_edition_digest)
        finally:
            reopened.close()

    def test_stale_receipt_rejected_after_mutation(self) -> None:
        """TRAP-35: 上游词典变更推进世代后，沿用旧回执提交反馈立即触发陈旧异常。"""
        slip = self._issue_sample()
        self.lex.upsert_sed_rule(
            {
                "rule_id": "L-MUT-01",
                "source": "变更验证词",
                "canonical": "新版标准词",
                "priority": 12,
                "equiv_group": "grp-mut",
                "eff_start": "2026-01-01T00:00:00Z",
                "eff_end": "2027-01-01T00:00:00Z",
            },
            "2026-12-02T10:30:00Z",
        )
        chk = self.svc.verify_sed_receipt(slip.sed_receipt_id)
        self.assertFalse(chk.sed_valid)
        self.assertIn("lexicon", chk.sed_mismatched)
        with self.assertRaises(SeedBatchStaleReceiptError):
            self.svc.submit_sed_feedback(slip.sed_receipt_id, "stale-note", "2026-12-02T10:35:00Z")

    def test_edition_vector_propagation(self) -> None:
        """TRAP-53: 限制项更新推进 restriction 世代并反映在四维版本向量中。"""
        ed0 = self.svc.read_sed_editions()
        self.rest.set_sed_restriction(
            {
                "item_id": "SED-801",
                "reason": "SED_PROP_TEST",
                "win_start": "2026-05-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:20:00Z",
        )
        ed1 = self.svc.read_sed_editions()
        self.assertEqual(ed1.sed_res_g, ed0.sed_res_g + 1)

    def test_feedback_accepted_on_live_receipt(self) -> None:
        slip = self._issue_sample()
        res = self.svc.submit_sed_feedback(slip.sed_receipt_id, "confirm_ok", "2026-12-02T10:05:00Z")
        self.assertTrue(res["accepted"])
        self.assertEqual(res["feedback_count"], 1)

    def test_missing_receipt_returns_not_found(self) -> None:
        chk = self.svc.verify_sed_receipt("TRL-MISSING-000")
        self.assertFalse(chk.sed_valid)
        self.assertEqual(chk.sed_block_reason, "SED_RECEIPT_NOT_FOUND")

    def test_receipt_digest_deterministic(self) -> None:
        s1 = self._issue_sample()
        s2 = self._issue_sample()
        self.assertEqual(s1.sed_edition_digest, s2.sed_edition_digest)
        self.assertEqual(s1.sed_receipt_id, s2.sed_receipt_id)


if __name__ == "__main__":
    unittest.main()
