import hashlib
import importlib.util
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("runner", ROOT / "scripts/run_pdca.py")
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)

class PipelineTests(unittest.TestCase):
    def test_phone_variants(self):
        national = "90" + "0000" + "0000"
        expected = "81" + national
        variants = [
            "0" + national,
            "  ０９０－" + "００００－００００  ",
            "+81 " + national,
            "0081" + national,
            "81" + national,
            "+81 (0)" + national,
        ]
        for value in variants:
            self.assertEqual(r.capi.normalize_japanese_phone(value), expected)
            self.assertEqual(r.capi.hash_phone(value), hashlib.sha256(expected.encode()).hexdigest())

    def test_invalid_phone(self):
        for value in (None, "", "abc", "123", 12345):
            self.assertIsNone(r.capi.hash_phone(value))

    def test_event_ids_are_stable(self):
        a = r.capi.salonboard_event_id("Schedule", "SYNTHETIC_1")
        self.assertEqual(a, r.capi.salonboard_event_id("Schedule", "SYNTHETIC_1"))
        self.assertNotEqual(a, r.capi.salonboard_event_id("Purchase", "SYNTHETIC_1"))

    def test_suppression_and_expiry(self):
        now = 1800000000
        args = dict(event_name="Lead", event_id="synthetic", event_time=now,
                    phone=r.synthetic_phone(), action_source="chat", suppressed=False, now=now)
        self.assertEqual(r.capi.build_event(**args)[1], "ready")
        self.assertIsNone(r.capi.build_event(**dict(args, suppressed=True))[0])
        self.assertIsNone(r.capi.build_event(**dict(args, suppressed=None))[0])
        self.assertEqual(r.capi.build_event(**dict(args, event_time=now - 8 * 86400))[1], "expired")

    def test_missing_fields(self):
        hold = r.synthetic_hold()
        hold["coupon_name"] = ""
        hold["tel"] = ""
        result = r.monitor.check_holds([hold], r.capi.normalize_japanese_phone)
        self.assertEqual(result["incomplete"], 1)
        self.assertEqual(result["missing_by_field"]["coupon_name"], 1)
        self.assertEqual(result["missing_by_field"]["tel"], 1)
        self.assertNotIn(r.synthetic_phone(), str(result))

    def test_stale_history(self):
        now = datetime(2026, 12, 28, 8, 0, tzinfo=r.monitor.JST)
        self.assertEqual(r.monitor.check_freshness("2026-12-26T09:27:00+09:00", now), "stale")
        self.assertEqual(r.monitor.check_freshness(None, now), "missing")
        self.assertEqual(r.monitor.check_freshness((now - timedelta(hours=1)).isoformat(), now), "ok")

    def test_refetch_recovers(self):
        now = datetime(2026, 12, 28, 8, 0, tzinfo=r.monitor.JST)
        state = {"fresh": False, "refetches": 0}
        def fetch():
            stamp = now if state["fresh"] else now - timedelta(days=2)
            return {"holds": [r.synthetic_hold()], "last_successful_fetch": {
                k: stamp.isoformat() for k in ("booking_history", "HPB_予約一覧", "salonboard_csv")
            }}
        def refetch():
            state["fresh"] = True
            state["refetches"] += 1
        result = r.monitor.monitor_with_refetch(fetch, refetch, r.capi.normalize_japanese_phone, lambda: now)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(state["refetches"], 1)

    def test_aggregate_rejects_personal_data(self):
        with self.assertRaises(ValueError):
            r.aggregate.validate_aggregate({"project_code": "FP_CORE_PROJECT_CODE", "ph": "synthetic"})

    def test_scanner(self):
        scanner = r.load("scanner", "scripts/check_sensitive.py")
        sample = ("090" + "-" + "0000" + "-" + "0000").encode()
        self.assertTrue(scanner.inspect("sample.txt", sample))
        self.assertTrue(scanner.inspect("customer.db", b""))
        self.assertFalse(scanner.inspect("README.md", "集計値のみ".encode()))

    def test_dry_run(self):
        result = r.dry_run("all")
        self.assertEqual(result["external_writes"], 0)
        self.assertEqual(result["salonboard"]["status"], "ok")

if __name__ == "__main__":
    unittest.main()
