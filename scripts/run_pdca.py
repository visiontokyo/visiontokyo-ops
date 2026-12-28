#!/usr/bin/env python3
"""定期バッチの入口。ドライランは架空データのみで、外部通信しない。"""
import argparse
import importlib.util
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

capi = load("capi", "pipelines/line-capi/capi.py")
monitor = load("monitor", "pipelines/salonboard-monitor/monitor.py")
aggregate = load("aggregate", "pipelines/fp-core-sync/aggregate.py")
meta = load("meta", "pipelines/meta-ads/collect.py")
analyze = load("analyze", "pipelines/lp-pdca/analyze.py")

def synthetic_phone():
    return "090" + "0000" + "0000"

def synthetic_hold():
    return {
        "status": "held",
        "stylist": "omakase",
        "start": "2026-12-29T10:00",
        "name_kana": "".join(["テスト"]),
        "tel": synthetic_phone(),
        "coupon_name": "テストクーポン",
    }

def synthetic_measurement(now):
    events = []
    bookings = []
    stamp = int(now.timestamp())

    def add(channel, visitor, kind, attribution, variant="A", **extra):
        event = {
            "event_id": f"synthetic-{len(events) + 1}",
            "visitor_key": visitor,
            "channel": channel,
            "type": kind,
            "timestamp": stamp,
            "is_test": False,
            "attribution": dict(attribution),
            "experiment_id": f"{channel}-lp-test-1",
            "variant": variant,
        }
        if kind in {"hpb_click", "line_click"}:
            event["forwarded_attribution"] = dict(attribution)
        event.update(extra)
        events.append(event)

    meta_attr = {"utm_source": "meta", "utm_medium": "paid_social", "utm_campaign": "sample_campaign", "utm_content": "sample_creative"}
    yt_profile = {"utm_source": "youtube", "utm_medium": "shorts", "utm_campaign": "hair_care", "utm_content": "channel_profile"}
    yt_video = {"utm_source": "youtube", "utm_medium": "shorts", "utm_campaign": "hair_care", "utm_content": "Y001_sample"}
    for i in range(4):
        visitor = f"synthetic-meta-{i}"
        variant = "A" if i % 2 == 0 else "B"
        add("meta", visitor, "lp_view", meta_attr, variant)
        if i == 0:
            add("meta", visitor, "hpb_click", meta_attr, variant)
    for i, attr in enumerate((yt_profile, yt_video)):
        visitor = f"synthetic-youtube-{i}"
        add("youtube", visitor, "lp_view", attr)
        add("youtube", visitor, "line_click", attr)
        add("youtube", visitor, "line_registration", attr)
    add("youtube", "synthetic-direct", "direct_line_click", yt_profile)
    add("youtube", "synthetic-direct", "direct_line_registration", yt_profile)
    bookings.extend([
        {"booking_key": "synthetic-booking-1", "channel": "meta", "variant": "A",
         "experiment_id": "meta-lp-test-1", "attribution": meta_attr, "status": "confirmed", "is_test": False},
        {"booking_key": "synthetic-booking-2", "channel": "youtube", "variant": "A",
         "experiment_id": "youtube-lp-test-1", "attribution": yt_video, "status": "confirmed", "is_test": False},
        {"booking_key": "synthetic-booking-3", "channel": "youtube", "variant": "A",
         "experiment_id": "youtube-lp-test-1", "attribution": yt_profile, "status": "cancelled", "is_test": False},
    ])
    experiment = {
        "days": 7, "guardrail_ok": True,
        "A": {"views": 400, "conversions": 40, "bookings": 4},
        "B": {"views": 400, "conversions": 52, "bookings": 5},
    }
    return {
        "meta_rows": [{"spend": "100", "impressions": "100", "clicks": "4"}],
        "events": events,
        "bookings": bookings,
        "known_youtube_contents": ["channel_profile", "Y001_sample"],
        "experiments": {
            "meta-lp-test-1": dict(experiment, channel="meta"),
            "youtube-lp-test-1": dict(experiment, channel="youtube"),
        },
        "health": {
            "delivering": True, "hours_without_lp_events": 0,
            "capi": {"attempts": 1, "failures": 0, "consecutive_failures": 0, "supports_hashed_phone": True},
            "hpb_status": 200,
        },
        "youtube_weeks": 0,
    }


def process_cycle(data, snapshot, now, connection):
    """収集済みデータを、監視・CAPI準備・集計・改善案作成へ順に通す。"""
    salonboard = monitor.inspect_snapshot(snapshot, capi.normalize_japanese_phone, now)
    capi.init_ledger(connection)
    counts = {}
    holds = snapshot.get("holds", []) if isinstance(snapshot, dict) else []
    if not isinstance(holds, list):
        holds = []
    for index, hold in enumerate(holds):
        if not isinstance(hold, dict) or hold.get("status") != "held":
            continue
        booking = dict(hold)
        booking.setdefault("booking_key", "")
        _, state = capi.prepare_booking_event(connection, booking, now=int(now.timestamp()))
        counts[state] = counts.get(state, 0) + 1
    report = analyze.build_report(data, salonboard, now.weekday())
    return {"salonboard": salonboard, "capi_preparation": counts, "analysis": report}


def dry_run(task):
    now = datetime.now(monitor.JST)
    snapshot = {
        "holds": [synthetic_hold()],
        "last_successful_fetch": {
            key: now.isoformat()
            for key in ("booking_history", "HPB_予約一覧", "salonboard_csv")
        },
    }
    result = {"mode": "dry-run", "task": task, "external_writes": 0, "synthetic": True}
    if task in {"morning", "all"}:
        event, state = capi.build_event(
            event_name="Lead",
            event_id=capi.line_event_id("Lead", "hold:synthetic"),
            event_time=int(now.timestamp()),
            phone=synthetic_phone(),
            action_source="chat",
            suppressed=False,
            now=int(now.timestamp()),
        )
        row = {key: None for key in aggregate.METRICS}
        row.update({
            "project_code": aggregate.project_code(dry_run=True),
            "date_jst": (now - timedelta(days=1)).date().isoformat(),
            "category": "site_daily_total",
            "ad_id": "ALL",
            "lp_variant_id": "ALL",
            "data_status": "missing",
        })
        aggregate.validate_aggregate(row, dry_run=True)
        result["meta_ads"] = "planned_read_only"
        result["capi"] = {"state": state, "ph_present": bool(event), "sent": 0}
        result["fp_core"] = "validated_synthetic_aggregate"
    result["salonboard"] = monitor.inspect_snapshot(snapshot, capi.normalize_japanese_phone, now)
    if task in {"morning", "all", "weekly"}:
        cycle_snapshot = dict(snapshot)
        hold = dict(synthetic_hold(), booking_key="synthetic-hold-1", event_time=int(now.timestamp()), suppressed=False)
        cycle_snapshot["holds"] = [hold, dict(hold)]
        connection = sqlite3.connect(":memory:")
        try:
            cycle = process_cycle(synthetic_measurement(now), cycle_snapshot, now, connection)
        finally:
            connection.close()
        result["pdca"] = cycle
    return result

def live(task):
    if os.environ.get("GITHUB_REF") != "refs/heads/main":
        raise RuntimeError("live_requires_main")
    if os.environ.get("ENABLE_LIVE_PDCA") != "true":
        raise RuntimeError("live_disabled")
    # 外部接続を追加するまでは、部分的な成功として扱わない。
    # Meta広告の取得関数は pipelines/meta-ads/collect.py にある。
    raise RuntimeError("live_adapters_not_configured")

def notify(codes):
    if os.environ.get("ENABLE_EXTERNAL_ALERTS") != "true":
        return "disabled"
    url = os.environ.get("OWNER_AI_ALERT_WEBHOOK_URL", "")
    if not url.startswith("https://"):
        raise RuntimeError("alert_configuration_missing")
    # 承認済みの「承認済み通知AI」専用中継先だけを設定する。
    body = json.dumps({"source": "visiontokyo-ops", "project_code": aggregate.project_code(), "issues": codes}).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20):
            pass
    except (urllib.error.URLError, TimeoutError):
        raise RuntimeError("alert_delivery_failed") from None
    return "sent"

def public_result(result):
    """公開リポジトリのログには、実データの集計値を出さない。"""
    if result.get("mode") != "live":
        return result
    safe = {"mode": "live"}
    for key in ("task", "status", "notification"):
        if key in result:
            safe[key] = result[key]
    if "issues" in result:
        safe["issues"] = result["issues"]
    return safe


def emit(result):
    result = public_result(result)
    text = json.dumps(result, ensure_ascii=False, sort_keys=True)
    print(text)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("```json\n" + json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n```\n")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["dry-run", "test-capi", "live"], default="dry-run")
    ap.add_argument("--task", choices=["morning", "monitor", "weekly", "all"], default="all")
    args = ap.parse_args()
    try:
        if args.mode == "dry-run":
            result = dry_run(args.task)
        elif args.mode == "test-capi":
            if os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
                raise RuntimeError("test_requires_manual_dispatch")
            if os.environ.get("GITHUB_REF") != "refs/heads/main":
                raise RuntimeError("test_requires_main")
            if os.environ.get("ENABLE_CAPI_TEST") != "true":
                raise RuntimeError("capi_test_disabled")
            now = int(datetime.now(monitor.JST).timestamp())
            event, _ = capi.build_event(
                event_name="Lead",
                event_id=capi.line_event_id("Lead", "synthetic:" + os.environ.get("GITHUB_RUN_ID", "local")),
                event_time=now,
                phone=synthetic_phone(),
                action_source="chat",
                suppressed=False,
                now=now,
            )
            result = {"mode": "test-capi", **capi.send_test([event])}
        else:
            result = live(args.task)
        emit(result)
        return 0
    except Exception as e:
        # 例外の原文には接続先や個人情報が含まれ得るため、既知のコードだけを出す。
        code = str(e) if isinstance(e, RuntimeError) else "internal_error"
        import re
        if not re.fullmatch(r"[a-z0-9_]{1,100}", code):
            code = "internal_error"
        result = {"mode": args.mode, "status": "alert", "issues": [code]}
        if args.mode == "live":
            try:
                result["notification"] = notify([code])
            except Exception:
                result["notification"] = "failed"
        emit(result)
        return 1

if __name__ == "__main__":
    sys.exit(main())
