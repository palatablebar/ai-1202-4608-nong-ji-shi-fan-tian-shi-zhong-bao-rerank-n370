"""端到端集成测试：覆盖 HTTP API、CLI 子命令、乐观锁、回滚、陈旧回执 409 与重启持久化。"""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, Tuple

from seedpacket.cli import run_sed_cli
from seedpacket.db_store import AgronomyLedger
from seedpacket.http_app import create_sed_http_server
from seedpacket.pipeline import VarietyTrialPipeline
from seedpacket.seed_loader import load_sed_baseline_seed


class TestSeedBatchEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "seedpacket_e2e.sqlite3"
        self.store = AgronomyLedger(self.db_path)
        load_sed_baseline_seed(self.store.connection)
        self.pipe = VarietyTrialPipeline(self.store)
        self.server = create_sed_http_server("127.0.0.1", 0, self.pipe)
        self.port = int(self.server.server_address[1])
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=2.0)
        self.store.close()
        self._tmp.cleanup()

    def _http(self, method: str, path: str, body: Dict[str, Any] | None = None) -> Tuple[int, Dict[str, Any]]:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return int(resp.status), json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return int(err.code), json.loads(err.read().decode("utf-8"))

    def test_http_healthz_routes_and_query(self) -> None:
        st, hz = self._http("GET", "/healthz")
        self.assertEqual(st, 200)
        self.assertEqual(hz["status"], "ok")
        self.assertEqual(hz["journal_mode"], "wal")

        st, rt = self._http("GET", "/routes")
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(rt["routes"]), 10)

        st, qr = self._http(
            "POST",
            "/api/v1/varieties",
            {'text': '耐旱春玉米包 示范田', 'at': '2026-12-02T10:00:00Z', 'zone': ''},
        )
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(qr["recommended_varieties"]), 1)
        self.assertTrue(bool(qr["receipt"]["receipt_id"]))

    def test_http_stage_publish_restore_and_conflict(self) -> None:
        rows = [{'item_id': 'SED-807', 'title': '耐旱春播谷子试种包 禾本科M3', 'zone': '谷子科组', 'code': 'ML-DRT-03', 'tags': ['耐旱', '春播', '示范田', '谷子'], 'base_metric': 0.91, 'base_score': 0.88, 'exposure_pos': 3, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-04-01T00:00:00Z'}, {'item_id': '', 'title': '缺检疫号种子行', 'zone': '豆科', 'code': '', 'tags': [], 'base_metric': -1.0, 'base_score': 0.1}]
        st, stg = self._http("POST", "/api/v1/catalog/stage", {"batch_id": "e2e-b1", "rows": rows, "at": "2026-12-02T11:00:00Z"})
        self.assertEqual(st, 200)
        self.assertEqual(stg["accepted_count"], 1)
        self.assertEqual(len(stg["rejected"]), 1)

        st_bad, _ = self._http("POST", "/api/v1/catalog/publish", {"batch_id": "e2e-b1", "expected_generation": 9, "at": "2026-12-02T11:01:00Z"})
        self.assertEqual(st_bad, 409)

        st_ok, pub = self._http("POST", "/api/v1/catalog/publish", {"batch_id": "e2e-b1", "expected_generation": 1, "at": "2026-12-02T11:02:00Z"})
        self.assertEqual(st_ok, 200)
        self.assertEqual(pub["generation"], 2)

        st_res, rest = self._http("POST", "/api/v1/catalog/restore", {"target_generation": 1, "expected_generation": 2, "at": "2026-12-02T11:03:00Z"})
        self.assertEqual(st_res, 200)
        self.assertEqual(rest["generation"], 3)

    def test_http_stale_receipt_returns_409_and_reload_persists(self) -> None:
        st, qr = self._http("POST", "/api/v1/varieties", {'text': '耐旱春玉米包 示范田', 'at': '2026-12-02T10:00:00Z', 'zone': ''})
        self.assertEqual(st, 200)
        rid = qr["receipt"]["receipt_id"]

        st_v1, v1 = self._http("GET", f"/api/v1/receipts/{rid}")
        self.assertEqual(st_v1, 200)
        self.assertTrue(v1["valid"])

        self._http(
            "POST",
            "/api/v1/lexicon",
            {
                "rule_id": "L-E2E-01",
                "source": "联调别名",
                "canonical": "联调规范词",
                "priority": 15,
                "equiv_group": "e2e-grp",
                "at": "2026-12-02T11:10:00Z",
            },
        )
        st_fb, fb = self._http("POST", f"/api/v1/receipts/{rid}/feedback", {"note": "stale", "at": "2026-12-02T11:11:00Z"})
        self.assertEqual(st_fb, 409)
        self.assertFalse(fb["check"]["valid"])

    def test_http_restriction_survives_restore(self) -> None:
        rows = [{'item_id': 'SED-807', 'title': '耐旱春播谷子试种包 禾本科M3', 'zone': '谷子科组', 'code': 'ML-DRT-03', 'tags': ['耐旱', '春播', '示范田', '谷子'], 'base_metric': 0.91, 'base_score': 0.88, 'exposure_pos': 3, 'is_new': True, 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-04-01T00:00:00Z'}]
        self._http("POST", "/api/v1/catalog/stage", {"batch_id": "e2e-b2", "rows": rows, "at": "2026-12-02T11:00:00Z"})
        self._http("POST", "/api/v1/catalog/publish", {"batch_id": "e2e-b2", "expected_generation": 1, "at": "2026-12-02T11:01:00Z"})
        self._http(
            "POST",
            "/api/v1/restrictions",
            {
                "item_id": "SED-801",
                "reason": "SED_E2E_HOLD",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
                "at": "2026-12-02T11:02:00Z",
            },
        )
        self._http("POST", "/api/v1/catalog/restore", {"target_generation": 1, "expected_generation": 2, "at": "2026-12-02T11:03:00Z"})
        st, qr = self._http("POST", "/api/v1/varieties", {'text': '耐旱春玉米包 示范田', 'at': '2026-12-02T10:00:00Z', 'zone': ''})
        self.assertEqual(st, 200)
        returned_ids = {item["seed_id"] for item in qr["recommended_varieties"]}
        self.assertNotIn("SED-801", returned_ids)

    def test_cli_status_query_and_dirty_demo(self) -> None:
        cli_db = str(Path(self._tmp.name) / "cli_demo.sqlite3")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_sed_cli(["--db", cli_db, "status"])
        self.assertEqual(rc, 0)
        st_data = json.loads(buf.getvalue())
        self.assertEqual(st_data["editions"]["catalog"], 1)

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = run_sed_cli(["--db", cli_db, "demo-dirty"])
        self.assertEqual(rc2, 0)
        dirty_out = json.loads(buf2.getvalue())
        self.assertGreaterEqual(len(dirty_out["stage_isolation"]["rejected"]), 1)

    def test_archetype_specific_flow(self) -> None:
        if "diversity" == "experiment":
            late_q = dict({'text': '耐旱春玉米包 示范田', 'at': '2026-12-02T10:00:00Z', 'zone': ''})
            late_q["at"] = "2026-12-02T20:00:00Z"
            st, qr = self._http("POST", "/api/v1/varieties", late_q)
            self.assertEqual(st, 200)
            self.assertTrue(qr["breaker_tripped"])
            self.assertEqual(qr["experiment_arm"], "control")
        elif "diversity" == "dialog_rag":
            revoked_q = dict({'text': '耐旱春玉米包 示范田', 'at': '2026-12-02T10:00:00Z', 'zone': ''})
            revoked_q["user_id"] = "guest-expired"
            st, qr = self._http("POST", "/api/v1/varieties", revoked_q)
            self.assertEqual(st, 200)
            self.assertEqual(len(qr["recommended_varieties"]), 0)
            self.assertTrue(bool(qr["grounded_answer"]))
        else:
            st, ed = self._http("GET", "/api/v1/editions")
            self.assertEqual(st, 200)
            self.assertEqual(ed["editions"]["lexicon"], 1)

    def test_reopen_store_persists_editions_and_receipts(self) -> None:
        st, qr = self._http("POST", "/api/v1/varieties", {'text': '耐旱春玉米包 示范田', 'at': '2026-12-02T10:00:00Z', 'zone': ''})
        self.assertEqual(st, 200)
        rid = qr["receipt"]["receipt_id"]
        reopened = AgronomyLedger(self.db_path)
        try:
            pipe2 = VarietyTrialPipeline(reopened)
            chk = pipe2.verify_sed_receipt(rid)
            self.assertTrue(chk["valid"])
        finally:
            reopened.close()

    def test_http_bad_request_and_not_found_handled(self) -> None:
        st404, _ = self._http("GET", "/api/v1/does-not-exist")
        self.assertEqual(st404, 404)
        st400, _ = self._http("POST", "/api/v1/catalog/stage", {"batch_id": "bad", "rows": "not-a-list"})
        self.assertEqual(st400, 400)


if __name__ == "__main__":
    unittest.main()
