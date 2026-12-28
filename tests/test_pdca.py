
import copy
import importlib.util
import os
import sqlite3
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("pdca_runner", ROOT / "scripts/run_pdca.py")
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
a = r.analyze


class PdcaTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 28, 9, 0, tzinfo=r.monitor.JST)
        self.data = r.synthetic_measurement(self.now)

    def test_channels_and_cancellations(self):
        result = a.aggregate_events(self.data["events"], self.data["bookings"])
        g = result["groups"]
        self.assertEqual(g["youtube:channel_profile"]["direct_line_registrations"], 1)
        self.assertEqual(g["youtube:channel_profile"]["line_registrations"], 1)
        self.assertEqual(g["youtube:channel_profile"]["valid_bookings"], 0)
        self.assertEqual(g["youtube:channel_profile"]["cancelled_bookings"], 1)
        self.assertEqual(g["youtube:video:Y001_sample"]["valid_bookings"], 1)
        self.assertEqual(sum(v["lp_views"] for k, v in g.items() if k.startswith("meta:")), 4)

    def test_test_events_and_duplicate_views(self):
        events = copy.deepcopy(self.data["events"][:1])
        duplicate = dict(events[0], event_id="another", timestamp=events[0]["timestamp"] + 10)
        test = dict(events[0], event_id="test", is_test=True)
        result = a.aggregate_events(events + [duplicate, test], [])
        self.assertEqual(next(iter(result["groups"].values()))["lp_views"], 1)

    def test_unknown_youtube_and_lost_attribution(self):
        events = copy.deepcopy(self.data["events"])
        yt = next(e for e in events if e["channel"] == "youtube")
        yt["attribution"]["utm_content"] = ""
        click = next(e for e in events if e["type"] == "hpb_click")
        click["forwarded_attribution"] = {}
        result = a.aggregate_events(events, [])
        self.assertIn("youtube:youtube_unknown", result["groups"])
        self.assertIn("attribution_not_forwarded", result["issues"])

    def test_decision_rules(self):
        e = copy.deepcopy(self.data["experiments"]["meta-lp-test-1"])
        self.assertEqual(a.decide(e)["decision"], "win")
        self.assertEqual(a.decide(dict(e, days=3))["decision"], "continue")
        self.assertEqual(a.decide(dict(e, ads_changed_this_week=True))["decision"], "deferred")
        self.assertEqual(a.decide(dict(e, measurement_gap_hours=24))["decision"], "invalid")
        reversed_booking = copy.deepcopy(e)
        reversed_booking["B"]["bookings"] = 1
        self.assertEqual(a.decide(reversed_booking)["decision"], "extend")
        self.assertEqual(a.decide(dict(e, first_test=True, half_lifts=[0.3, -0.1]))["decision"], "extend")
        loss = copy.deepcopy(e)
        loss["B"]["conversions"] = 20
        self.assertEqual(a.decide(loss)["decision"], "lose")
        srm = copy.deepcopy(e)
        srm["B"]["views"] = 800
        self.assertEqual(a.decide(srm)["reason"], "sample_ratio_mismatch")

    def test_missing_booking_data_defers_decision(self):
        report = a.build_report(self.data, {"status": "alert"}, 0)
        self.assertIn("salonboard_incomplete", report["issues"])
        self.assertTrue(all(d["decision"] == "deferred" for d in report["experiments"].values()))

    def test_missing_meta_is_not_zero(self):
        self.assertIsNone(a.summarize_meta(None)["spend_jpy"])
        self.data["meta_rows"] = None
        report = a.build_report(self.data, {"status": "ok"}, 2)
        self.assertIsNone(report["meta_ads"]["booking_cpa_jpy"])
        self.assertIn("meta_data_missing", report["issues"])

    def test_health_monitoring(self):
        health = copy.deepcopy(self.data["health"])
        health["hours_without_lp_events"] = 3
        health["capi"] = {"attempts": 10, "failures": 3, "consecutive_failures": 3, "supports_hashed_phone": False}
        issues = a.monitor_health(health)
        for issue in ("lp_events_missing", "capi_failure_rate_high", "capi_consecutive_failures", "capi_hashed_phone_unsupported"):
            self.assertIn(issue, issues)

    def test_capi_deduplication_and_hold(self):
        c = sqlite3.connect(":memory:")
        self.addCleanup(c.close)
        r.capi.init_ledger(c)
        booking = dict(r.synthetic_hold(), booking_key="synthetic-1", event_time=int(self.now.timestamp()), suppressed=False)
        event, state = r.capi.prepare_booking_event(c, booking, now=int(self.now.timestamp()))
        self.assertEqual(state, "ready")
        self.assertEqual(event["user_data"]["ph"], [r.capi.hash_phone(r.synthetic_phone())])
        self.assertEqual(r.capi.prepare_booking_event(c, booking, now=int(self.now.timestamp()))[1], "duplicate")
        self.assertEqual(r.capi.prepare_booking_event(c, dict(booking, coupon_name=""), now=int(self.now.timestamp()))[1], "held_missing_booking_fields")
        self.assertEqual(r.capi.prepare_booking_event(c, dict(booking, status="cancelled"), now=int(self.now.timestamp()))[1], "cancelled")

    def test_environment_configuration_required(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch("urllib.request.urlopen") as network:
            with self.assertRaisesRegex(RuntimeError, "meta_configuration_missing"):
                r.meta.collect("2026-12-27", "2026-12-27")
            with self.assertRaisesRegex(RuntimeError, "test_configuration_missing"):
                r.capi.send_test([])
            with self.assertRaisesRegex(RuntimeError, "live_requires_main"):
                r.live("all")
            network.assert_not_called()

    def test_meta_uses_environment_id(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b'{"data": []}'
        account = "act_" + "1" * 12
        env = {"META_ADS_TOKEN": "dummy", "META_GRAPH_API_VERSION": "v1.0", "META_AD_ACCOUNT_ID": account}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch("urllib.request.urlopen", return_value=response) as network:
            self.assertEqual(r.meta.collect("2026-12-27", "2026-12-27"), [])
            self.assertIn("/" + account + "/insights", network.call_args[0][0].full_url)

    def test_live_disabled_and_public_output(self):
        with mock.patch.dict(os.environ, {"GITHUB_REF": "refs/heads/main"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "live_disabled"):
                r.live("all")
        safe = r.public_result({"mode": "live", "task": "all", "analysis": {"private_metric": 1}})
        self.assertEqual(safe, {"mode": "live", "task": "all"})

    def test_dry_run_no_network(self):
        with mock.patch("urllib.request.urlopen") as network:
            for task in ("morning", "monitor", "weekly", "all"):
                result = r.dry_run(task)
                self.assertEqual(result["external_writes"], 0)
            network.assert_not_called()

    def test_scanner_internal_ids(self):
        scanner = r.load("scanner_extra", "scripts/check_sensitive.py")
        for sample in [
            "act_" + "123456" + "789012",
            "https://drive.google.com/drive/" + "folders/" + "abcdefghijklmnop",
            '"pixel_id": "' + "123456" + '"',
        ]:
            self.assertTrue(scanner.inspect("sample.txt", sample.encode()))
        with mock.patch.dict(os.environ, {"PUBLIC_SCAN_DENYLIST": "private-custom-value"}):
            self.assertTrue(scanner.inspect("sample.txt", b"private-custom-value"))


if __name__ == "__main__":
    unittest.main()
