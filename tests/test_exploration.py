"""M8 新品探索加权与分流护栏测试。

覆盖业务约定与深度陷阱：

* TRAP-55：同一推广站在同一分流层多次申领稳定落入同一分桶，换层独立另算
  （SHA-256 稳定哈希，跨进程一致，不使用进程内随机化的内置 hash）；
* TRAP-56：护栏只认申领时点已到齐（sampled_at/arrived_at <= at）的观测，
  晚到记录不能让更早的申领提前熔断；
* TRAP-57：样本失衡（SRM）或处理臂失败率越界才触发熔断，触发后推荐清单照常
  产出，仅停止新品探索加权，有效臂回退 control；
* TRAP-58：阈值带最小样本与卡方显著性门槛，小样本优质新品不被误杀；
  探索臂下新品进入 ``sed_new_explore`` 配额桶并获得可观测权重。
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, Tuple

from seedpacket.cli import run_sed_cli
from seedpacket.db_store import AgronomyLedger
from seedpacket.exploration import (
    SedExplorationPolicy,
    sed_assign_station_bucket,
    sed_stable_bucket_digest,
    sed_stable_bucket_index,
)
from seedpacket.http_app import create_sed_http_server
from seedpacket.pipeline import VarietyTrialPipeline
from seedpacket.seed_loader import load_sed_baseline_seed
from seedpacket.soil_moisture_feed.contracts import SeedBatchTelemetryPoint
from seedpacket.soil_moisture_feed.field_sensors import (
    SedGuardrailPolicy,
    sed_compute_srm_guardrail,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC_PATH = _REPO_ROOT / "src"
_QUERY = "耐旱春玉米包 示范田"
_AT_EARLY = "2026-12-02T10:00:00Z"
_AT_LATE = "2026-12-02T20:00:00Z"


def _point(
    seed_id: str = "SED-803",
    *,
    arm: str = "treatment",
    impr: int = 0,
    fail: int = 0,
    sampled_at: str = "2026-12-02T12:00:00Z",
    arrived_at: str = "2026-12-02T12:05:00Z",
    value: float = 0.9,
) -> SeedBatchTelemetryPoint:
    return SeedBatchTelemetryPoint(
        seed_id=seed_id,
        sed_obs_val=value,
        sed_obs_unit="ratio",
        sed_schema_ver="v2",
        sed_sampled_at=sampled_at,
        sed_arrived_at=arrived_at,
        sed_exp_arm=arm,
        sed_arm_impr=impr,
        sed_arm_fail=fail,
    )


def _find_station_for_arm(layer: str, arm: str, policy: SedExplorationPolicy | None = None) -> str:
    """在固定层下扫描出一个确定性落入指定臂的推广站标识（测试专用）。"""
    pol = policy or SedExplorationPolicy()
    for idx in range(500):
        sid = f"station-scan-{idx:03d}"
        if sed_assign_station_bucket(sid, layer, pol).arm == arm:
            return sid
    raise AssertionError(f"未找到落入 {arm} 臂的推广站")


class TestSeedBatchStableBucketing(unittest.TestCase):
    """TRAP-55：推广站×分流层确定性分桶。"""

    def test_same_station_layer_always_same_bucket(self) -> None:
        for _ in range(20):
            b1 = sed_assign_station_bucket("station-001", "layer_primary")
            b2 = sed_assign_station_bucket("station-001", "layer_primary")
            self.assertEqual(b1, b2)
        idx_direct = sed_stable_bucket_index("station-001", "layer_primary", 100)
        bucket = sed_assign_station_bucket("station-001", "layer_primary")
        self.assertEqual(bucket.bucket_index, idx_direct)
        self.assertGreaterEqual(bucket.bucket_index, 0)
        self.assertLess(bucket.bucket_index, 100)
        self.assertEqual(len(bucket.hash_digest), 64)

    def test_bucket_matches_independent_sha256_scheme(self) -> None:
        import hashlib

        salt = "seedpacket-trial-exploration-v1"
        key = f"{salt}\x1flayer=layer_demo|station=station-xyz"
        expect_digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        expect_idx = int.from_bytes(bytes.fromhex(expect_digest[:16]), "big") % 100
        digest = sed_stable_bucket_digest("station-xyz", "layer_demo", salt)
        self.assertEqual(digest, expect_digest)
        self.assertEqual(sed_stable_bucket_index("station-xyz", "layer_demo", 100, salt), expect_idx)

    def test_layer_switch_recomputes_independently(self) -> None:
        same_station = "station-001"
        b_layer_a = sed_assign_station_bucket(same_station, "layer_a")
        b_layer_b = sed_assign_station_bucket(same_station, "layer_b")
        self.assertNotEqual(b_layer_a.scope_key, b_layer_b.scope_key)
        self.assertNotEqual(b_layer_a.hash_digest, b_layer_b.hash_digest)
        self.assertEqual(b_layer_a.station_id, b_layer_b.station_id)
        self.assertEqual(b_layer_a.layer, "layer_a")
        self.assertEqual(b_layer_b.layer, "layer_b")
        # 换层后再次回到原层仍落回原桶（层作用域双向稳定）。
        self.assertEqual(
            sed_assign_station_bucket(same_station, "layer_a").bucket_index,
            b_layer_a.bucket_index,
        )

    def test_anonymous_station_defaults_to_control(self) -> None:
        bucket = sed_assign_station_bucket("", "layer_demo")
        self.assertFalse(bucket.identity_present)
        self.assertEqual(bucket.arm, "control")
        self.assertEqual(bucket.bucket_index, 0)
        bucket_blank = sed_assign_station_bucket("   ", "  ")
        self.assertFalse(bucket_blank.identity_present)

    def test_treatment_share_mapping_and_validation(self) -> None:
        pol = SedExplorationPolicy(bucket_count=100, treatment_share=0.5)
        self.assertEqual(pol.treatment_bucket_count, 50)
        arms = [sed_assign_station_bucket(f"st-{i:04d}", "layer-share", pol).arm for i in range(400)]
        treat_ratio = arms.count("treatment") / len(arms)
        self.assertAlmostEqual(treat_ratio, 0.5, delta=0.12)
        with self.assertRaises(ValueError):
            SedExplorationPolicy(bucket_count=0)
        with self.assertRaises(ValueError):
            SedExplorationPolicy(treatment_share=1.5)

    def test_bucket_stable_across_processes(self) -> None:
        """跨进程重算必须得到同一桶（哈希不依赖进程随机种子）。"""
        code = (
            "import sys; sys.path.insert(0, %r);"
            "from seedpacket.exploration import sed_assign_station_bucket;"
            "b = sed_assign_station_bucket('station-crossproc', 'layer_cross');"
            "print(b.bucket_index, b.arm, b.hash_digest)"
        ) % str(_SRC_PATH)
        env = dict(os.environ)
        env["PYTHONPATH"] = str(_SRC_PATH)
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        idx, arm, digest = proc.stdout.strip().split()
        local = sed_assign_station_bucket("station-crossproc", "layer_cross")
        self.assertEqual(int(idx), local.bucket_index)
        self.assertEqual(arm, local.arm)
        self.assertEqual(digest, local.hash_digest)


class TestSeedBatchPointInTimeGuardrail(unittest.TestCase):
    """TRAP-56 / TRAP-58：时点护栏统计与小样本保护。"""

    def test_empty_or_zero_observations_healthy(self) -> None:
        summary = sed_compute_srm_guardrail([], _AT_EARLY)
        self.assertFalse(summary.sed_breached)
        self.assertEqual(summary.sed_ctrl_n, 0)
        self.assertEqual(summary.sed_trt_n, 0)
        data = summary.serialize_sed_guardrail()
        self.assertIn("srm_chi2", data)
        self.assertIn("breach_codes", data)

    def test_srm_imbalance_breach(self) -> None:
        readings = [
            _point("SED-801", arm="control", impr=100, fail=2),
            _point("SED-803", arm="treatment", impr=10, fail=1),
        ]
        summary = sed_compute_srm_guardrail(readings, _AT_LATE)
        self.assertTrue(summary.sed_breached)
        self.assertIn("SED_GUARDRAIL_SRM_BREACH", summary.sed_breach_codes)
        self.assertGreater(summary.sed_chi2, SedGuardrailPolicy().srm_chi2_critical)
        self.assertTrue(bool(summary.sed_breach_msg))
        self.assertEqual(summary.sed_ctrl_n, 100)
        self.assertEqual(summary.sed_trt_n, 10)

    def test_failure_rate_breach(self) -> None:
        readings = [_point("SED-803", arm="treatment", impr=40, fail=12)]
        summary = sed_compute_srm_guardrail(readings, _AT_LATE)
        self.assertTrue(summary.sed_breached)
        self.assertIn("SED_GUARDRAIL_FAILURE_RATE_BREACH", summary.sed_breach_codes)
        self.assertAlmostEqual(summary.sed_fail_rate, 0.3, places=4)

    def test_small_sample_good_new_variety_not_killed(self) -> None:
        # 小样本下即使失败比例看起来高，也不达最小样本门槛，不触发熔断。
        readings = [_point("SED-803", arm="treatment", impr=5, fail=3)]
        summary = sed_compute_srm_guardrail(readings, _AT_LATE)
        self.assertFalse(summary.sed_breached)
        self.assertEqual(summary.sed_breach_codes, ())

    def test_balanced_healthy_traffic_not_breached(self) -> None:
        readings = [
            _point("SED-802", arm="control", impr=120, fail=6),
            _point("SED-803", arm="treatment", impr=120, fail=10),
        ]
        summary = sed_compute_srm_guardrail(readings, _AT_LATE)
        self.assertFalse(summary.sed_breached, msg=summary.sed_breach_msg)
        self.assertAlmostEqual(summary.sed_chi2, 0.0, places=4)

    def test_late_arriving_record_cannot_stop_early_claim(self) -> None:
        # 观测采样于 11:00，但 12:00 才到达；10:00 的申领不可见。
        late_reading = _point(
            "SED-803",
            arm="treatment",
            impr=80,
            fail=60,
            sampled_at="2026-12-02T11:00:00Z",
            arrived_at="2026-12-02T12:00:00Z",
        )
        early = sed_compute_srm_guardrail([late_reading], _AT_EARLY)
        self.assertFalse(early.sed_breached)
        self.assertEqual(early.sed_visible_points, 0)
        self.assertEqual(early.sed_trt_n, 0)
        later = sed_compute_srm_guardrail([late_reading], "2026-12-02T12:05:00Z")
        self.assertTrue(later.sed_breached)
        self.assertEqual(later.sed_visible_points, 1)

    def test_arm_alias_and_policy_override(self) -> None:
        readings = [
            _point("SED-801", arm="ctrl", impr=60, fail=1),
            _point("SED-803", arm="trt", impr=60, fail=18),
        ]
        summary = sed_compute_srm_guardrail(readings, _AT_LATE)
        self.assertEqual(summary.sed_ctrl_n, 60)
        self.assertEqual(summary.sed_trt_n, 60)
        # 自定义更宽的失败率门槛后，30% 失败率不再越界。
        loose = SedGuardrailPolicy(fail_rate_max=0.5, fail_min_exposures=10)
        summary_loose = sed_compute_srm_guardrail(readings, _AT_LATE, loose)
        self.assertNotIn("SED_GUARDRAIL_FAILURE_RATE_BREACH", summary_loose.sed_breach_codes)


class TestSeedBatchExplorationPipeline(unittest.TestCase):
    """TRAP-55/57/58：管道级分桶、加权与熔断联动。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "seedpacket_explore.sqlite3"
        self.store = AgronomyLedger(self.db_path)
        load_sed_baseline_seed(self.store.connection)
        self.pipe = VarietyTrialPipeline(self.store)
        self.layer = "layer_demo"
        self.treat_station = _find_station_for_arm(self.layer, "treatment")
        self.ctrl_station = _find_station_for_arm(self.layer, "control")

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _query(self, station: str = "", layer: str = "", at: str = _AT_EARLY, **kwargs: Any) -> Dict[str, Any]:
        return self.pipe.execute_sed_query(
            _QUERY,
            at=at,
            station_id=station,
            layer=layer,
            limit=5,
            **kwargs,
        )

    def test_treatment_station_weights_new_varieties(self) -> None:
        qr = self._query(station=self.treat_station, layer=self.layer)
        self.assertEqual(qr["experiment_arm"], "treatment")
        self.assertFalse(qr["breaker_tripped"])
        ex = qr["exploration"]
        self.assertTrue(ex["weighting_enabled"])
        self.assertAlmostEqual(ex["new_variety_boost"], 0.35, places=6)
        self.assertEqual(ex["effective_arm"], "treatment")
        self.assertEqual(ex["assigned_arm"], "treatment")
        self.assertEqual(ex["station_id"], self.treat_station)
        self.assertEqual(ex["layer"], self.layer)

        entries = {e["seed_id"]: e for e in qr["recommended_varieties"]}
        self.assertIn("SED-803", entries)
        self.assertIn("SED-804", entries)
        for new_id in ("SED-803", "SED-804"):
            entry = entries[new_id]
            self.assertEqual(entry["assigned_arm"], "treatment")
            self.assertAlmostEqual(entry["exploration_weight"], 0.35, places=6)
            self.assertEqual(entry["decision_reason"], "SED_NEW_EXPLORATION_WEIGHTED")
        # 探索臂下新品独立配额桶，且配额总和与清单条数一致。
        self.assertIn("sed_new_explore", qr["quota_allocation"])
        self.assertEqual(sum(qr["quota_allocation"].values()), len(qr["recommended_varieties"]))

    def test_control_station_has_no_exploration_weight(self) -> None:
        qr = self._query(station=self.ctrl_station, layer=self.layer)
        self.assertEqual(qr["experiment_arm"], "control")
        self.assertFalse(qr["exploration"]["weighting_enabled"])
        self.assertEqual(qr["exploration"]["new_variety_boost"], 0.0)
        for entry in qr["recommended_varieties"]:
            self.assertEqual(entry.get("assigned_arm"), "control")
            self.assertNotIn("exploration_weight", entry)
            self.assertNotEqual(entry["decision_reason"], "SED_NEW_EXPLORATION_WEIGHTED")
        self.assertNotIn("sed_new_explore", qr["quota_allocation"])

    def test_repeated_claims_same_station_layer_identical_list(self) -> None:
        q1 = self._query(station=self.treat_station, layer=self.layer)
        q2 = self._query(station=self.treat_station, layer=self.layer)
        ids1 = [e["seed_id"] for e in q1["recommended_varieties"]]
        ids2 = [e["seed_id"] for e in q2["recommended_varieties"]]
        self.assertEqual(ids1, ids2)
        self.assertEqual(q1["experiment_arm"], q2["experiment_arm"])
        scores1 = [e["final_score"] for e in q1["recommended_varieties"]]
        scores2 = [e["final_score"] for e in q2["recommended_varieties"]]
        self.assertEqual(scores1, scores2)

    def test_same_station_different_layer_is_separate_bucket(self) -> None:
        q_a = self._query(station=self.treat_station, layer="layer_alpha")
        q_b = self._query(station=self.treat_station, layer="layer_beta")
        self.assertNotEqual(
            q_a["exploration"]["bucket_scope"],
            q_b["exploration"]["bucket_scope"],
        )
        expect_a = sed_assign_station_bucket(self.treat_station, "layer_alpha")
        self.assertEqual(q_a["exploration"]["bucket_index"], expect_a.bucket_index)
        self.assertEqual(q_a["exploration"]["assigned_arm"], expect_a.arm)

    def test_late_guardrail_breach_stops_weight_but_keeps_list(self) -> None:
        # 先写入一批 15:00 才到达的处理臂失败观测（小样本门槛之上、失败率越界）。
        ingest = self.pipe.ingest_sed_telemetry(
            {
                "item_id": "SED-803",
                "value": 0.7,
                "unit": "ratio",
                "sampled_at": "2026-12-02T14:50:00Z",
                "ingested_at": "2026-12-02T15:00:00Z",
                "arm": "treatment",
                "exposures": 60,
                "failures": 18,
            },
            "2026-12-02T15:00:00Z",
        )
        self.assertIn("telemetry_generation", ingest)

        # 申领时点 10:00：这批晚到观测不可见，探索照常加权。
        early = self._query(station=self.treat_station, layer=self.layer, at=_AT_EARLY)
        self.assertFalse(early["breaker_tripped"])
        self.assertTrue(early["exploration"]["weighting_enabled"])
        self.assertEqual(early["experiment_arm"], "treatment")
        self.assertTrue(
            any(e.get("exploration_weight", 0.0) > 0.0 for e in early["recommended_varieties"])
        )

        # 申领时点 20:00：观测已到齐且失败率越界 → 熔断；清单仍出满 5 个品种。
        late = self._query(station=self.treat_station, layer=self.layer, at=_AT_LATE)
        self.assertTrue(late["breaker_tripped"])
        self.assertEqual(late["experiment_arm"], "control")
        self.assertFalse(late["exploration"]["weighting_enabled"])
        self.assertEqual(late["exploration"]["effective_arm"], "control")
        self.assertEqual(late["exploration"]["breaker_source"], "point_in_time_guardrail")
        self.assertTrue(bool(late["breaker_reason"]))
        self.assertGreaterEqual(len(late["recommended_varieties"]), 1)
        self.assertEqual(len(late["recommended_varieties"]), 5)
        self.assertTrue(all("exploration_weight" not in e for e in late["recommended_varieties"]))
        # 熔断发生在查询读路径，不写世代/不污染回执：回执仍可核验有效。
        chk = self.pipe.verify_sed_receipt(late["receipt"]["receipt_id"])
        self.assertTrue(chk["valid"], msg=getattr(chk, "sed_mismatched", ""))

    def test_seeded_late_scenario_trips_at_2000_but_not_at_1000(self) -> None:
        # 基线样例自带 12:05 后到达的臂观测（失败率 0.25），10:00 不可见、20:00 越界。
        early = self._query(at=_AT_EARLY)
        self.assertFalse(early["breaker_tripped"])
        self.assertFalse(early["telemetry"]["guardrail"]["breached"])
        late = self._query(at=_AT_LATE)
        self.assertTrue(late["breaker_tripped"])
        self.assertEqual(late["experiment_arm"], "control")
        self.assertIn(
            "SED_GUARDRAIL_FAILURE_RATE_BREACH",
            late["telemetry"]["guardrail"]["breach_codes"],
        )
        self.assertEqual(len(late["recommended_varieties"]), 5)

    def test_manual_breaker_switch_stops_weight_and_reset_restores(self) -> None:
        self.pipe.trip_sed_breaker("SED_TEST_MANUAL_TRIP", "2026-12-02T09:00:00Z")
        tripped = self._query(station=self.treat_station, layer=self.layer, at=_AT_EARLY)
        self.assertTrue(tripped["breaker_tripped"])
        self.assertEqual(tripped["experiment_arm"], "control")
        self.assertFalse(tripped["exploration"]["weighting_enabled"])
        self.assertEqual(tripped["exploration"]["breaker_source"], "manual_breaker_switch")
        self.assertEqual(len(tripped["recommended_varieties"]), 5)

        self.pipe.reset_sed_breaker("2026-12-02T10:30:00Z")
        restored = self._query(station=self.treat_station, layer=self.layer, at=_AT_EARLY)
        self.assertFalse(restored["breaker_tripped"])
        self.assertEqual(restored["experiment_arm"], "treatment")
        self.assertTrue(restored["exploration"]["weighting_enabled"])

    def test_breaker_status_visible_in_health_snapshot(self) -> None:
        status = self.pipe.read_sed_status()
        self.assertFalse(status["breaker_tripped"])
        self.pipe.trip_sed_breaker("SED_STATUS_CHECK", "2026-12-02T09:05:00Z")
        self.assertTrue(self.pipe.read_sed_status()["breaker_tripped"])


class TestSeedBatchExplorationCliHttp(unittest.TestCase):
    """CLI 与 HTTP 入口的 station/layer 透传。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "seedpacket_explore_e2e.sqlite3"
        self.store = AgronomyLedger(self.db_path)
        load_sed_baseline_seed(self.store.connection)
        self.pipe = VarietyTrialPipeline(self.store)
        self.server = create_sed_http_server("127.0.0.1", 0, self.pipe)
        self.port = int(self.server.server_address[1])
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()
        self.layer = "layer_http"
        self.station = _find_station_for_arm(self.layer, "treatment")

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

    def test_cli_station_id_flag_drives_bucket(self) -> None:
        cli_db = str(Path(self._tmp.name) / "cli_explore.sqlite3")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_sed_cli(
                [
                    "--db", cli_db,
                    "rerank-varieties",
                    "--query", _QUERY,
                    "--at", _AT_EARLY,
                    "--station-id", self.station,
                    "--layer", self.layer,
                ]
            )
        self.assertEqual(rc, 0, msg=buf.getvalue())
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["exploration"]["station_id"], self.station)
        self.assertEqual(payload["exploration"]["layer"], self.layer)
        expect = sed_assign_station_bucket(self.station, self.layer)
        self.assertEqual(payload["experiment_arm"], expect.arm)

    def test_http_post_and_get_carry_station_layer(self) -> None:
        st, qr = self._http(
            "POST",
            "/api/v1/varieties",
            {"query": _QUERY, "at": _AT_EARLY, "station_id": self.station, "layer": self.layer},
        )
        self.assertEqual(st, 200)
        self.assertEqual(qr["experiment_arm"], "treatment")
        self.assertTrue(qr["exploration"]["weighting_enabled"])
        self.assertGreaterEqual(len(qr["recommended_varieties"]), 1)

        st_get, qr_get = self._http(
            "GET",
            f"/api/v1/varieties?query={urllib.parse.quote(_QUERY)}&at={_AT_EARLY}"
            f"&station_id={self.station}&layer={self.layer}",
        )
        self.assertEqual(st_get, 200)
        self.assertEqual(qr_get["exploration"]["bucket_index"], qr["exploration"]["bucket_index"])

    def test_http_late_breach_returns_list_without_weight(self) -> None:
        st, qr = self._http(
            "POST",
            "/api/v1/varieties",
            {"query": _QUERY, "at": _AT_LATE, "station_id": self.station, "layer": self.layer},
        )
        self.assertEqual(st, 200)
        self.assertTrue(qr["breaker_tripped"])
        self.assertEqual(qr["experiment_arm"], "control")
        self.assertFalse(qr["exploration"]["weighting_enabled"])
        self.assertEqual(len(qr["recommended_varieties"]), 5)
        self.assertTrue(all("exploration_weight" not in e for e in qr["recommended_varieties"]))


class TestSeedBatchExplorationServiceFacade(unittest.TestCase):
    """M8 服务门面：直接基于台账连接完成分桶 + 时点护栏 + 熔断汇总。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AgronomyLedger(Path(self._tmp.name) / "seedpacket_facade.sqlite3")
        load_sed_baseline_seed(self.store.connection)
        from seedpacket.exploration import SeedBatchExplorationService

        self.svc = SeedBatchExplorationService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_facade_decision_matches_pipeline_semantics(self) -> None:
        station = _find_station_for_arm("layer_facade", "treatment")
        early = self.svc.resolve_decision(station, "layer_facade", at=_AT_EARLY)
        self.assertEqual(early.effective_arm, "treatment")
        self.assertTrue(early.weighting_enabled)
        self.assertFalse(early.breaker_tripped)
        late = self.svc.resolve_decision(station, "layer_facade", at=_AT_LATE)
        self.assertTrue(late.breaker_tripped)
        self.assertEqual(late.effective_arm, "control")
        self.assertFalse(late.weighting_enabled)
        self.assertTrue(late.guardrail.sed_breached)

    def test_facade_serialization_is_json_ready(self) -> None:
        payload = self.svc.serialize_decision("station-001", "layer_demo", at=_AT_EARLY)
        raw = json.dumps(payload, ensure_ascii=False)
        self.assertTrue(raw)
        self.assertIn("guardrail", payload)


if __name__ == "__main__":
    unittest.main()
