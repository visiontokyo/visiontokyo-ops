
#!/usr/bin/env python3
"""広告LPとYouTube下LPを分けて集計し、改善案を作る。外部送信はしない。"""
import math
import re
from collections import defaultdict

UTM = ("utm_source", "utm_medium", "utm_campaign", "utm_content")
EVENT_TYPES = {
    "lp_view", "diagnosis_start", "diagnosis_complete", "hpb_click",
    "line_click", "line_registration", "direct_line_click", "direct_line_registration",
}


def ratio(a, b):
    return a / b if b else None


def youtube_group(attribution):
    content = attribution.get("utm_content") or ""
    if attribution.get("utm_source") != "youtube" or attribution.get("utm_medium") != "shorts":
        return "youtube_unknown"
    if not re.fullmatch(r"[a-z0-9_-]{1,80}", attribution.get("utm_campaign") or ""):
        return "youtube_unknown"
    if content == "channel_profile":
        return "channel_profile"
    if re.fullmatch(r"[A-Za-z][0-9]{1,8}_[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", content):
        return "video:" + content
    return "youtube_unknown"


def empty():
    return {
        "lp_views": 0, "diagnosis_start": 0, "diagnosis_complete": 0,
        "hpb_clicks": 0, "line_clicks": 0, "line_registrations": 0,
        "line_reregistrations": 0, "direct_line_clicks": 0,
        "direct_line_registrations": 0, "direct_line_reregistrations": 0,
        "valid_bookings": 0, "cancelled_bookings": 0,
    }


def aggregate_events(events, bookings, known_youtube_contents=None):
    """匿名の訪問キーを使い、件数だけを返す。欠損値は推測で補わない。"""
    if not isinstance(events, list) or not isinstance(bookings, list):
        raise ValueError("measurement_unavailable")
    groups = defaultdict(empty)
    visitors = defaultdict(set)
    cta_visitors = defaultdict(set)
    seen_views = {}
    seen_events = set()
    issues = set()

    def classify(item):
        attr = item.get("attribution") or {}
        if not isinstance(attr, dict):
            raise ValueError("invalid_attribution")
        source = attr.get("utm_source")
        channel = item.get("channel")
        if source == "youtube" or channel == "youtube":
            group = youtube_group(attr)
            content = attr.get("utm_content")
            if known_youtube_contents is not None and content not in known_youtube_contents:
                group = "youtube_unknown"
            if group == "youtube_unknown":
                issues.add("youtube_attribution_missing")
            return "youtube:" + group
        if channel == "meta" and (item.get("traffic") == "meta_paid" or (source in {"meta", "facebook", "instagram"} and attr.get("utm_medium") in {"paid", "paid_social", "cpc"})):
            variant = item.get("variant")
            experiment = item.get("experiment_id")
            if variant not in {"A", "B"} or not isinstance(experiment, str) or not re.fullmatch(r"[a-z0-9_-]{1,80}", experiment):
                issues.add("meta_experiment_missing")
                return "meta:unknown"
            return f"meta:{experiment}:{variant}"
        return "other"

    for event in events:
        if not isinstance(event, dict):
            raise ValueError("invalid_event")
        if event.get("is_test") is not False:
            continue
        kind = event.get("type")
        if kind not in EVENT_TYPES:
            raise ValueError("invalid_event_type")
        eid = event.get("event_id")
        visitor = event.get("visitor_key")
        timestamp = event.get("timestamp")
        if not isinstance(eid, str) or not eid or not isinstance(visitor, str) or not visitor:
            raise ValueError("event_identity_missing")
        if eid in seen_events:
            continue
        seen_events.add(eid)
        group = classify(event)
        if kind in {"direct_line_click", "direct_line_registration"}:
            # 直接LINEはLPを経由しないため、LP経由とは別に数える。
            if kind == "direct_line_click":
                groups[group]["direct_line_clicks"] += 1
            elif event.get("repeat") is True:
                groups[group]["direct_line_reregistrations"] += 1
            else:
                groups[group]["direct_line_registrations"] += 1
            continue
        if kind in {"hpb_click", "line_click"}:
            forwarded = event.get("forwarded_attribution")
            attr = event.get("attribution") or {}
            if not isinstance(forwarded, dict) or any((forwarded.get(k) or "") != (attr.get(k) or "") for k in UTM):
                issues.add("attribution_not_forwarded")
        if kind == "lp_view":
            if not isinstance(timestamp, (int, float)) or isinstance(timestamp, bool):
                raise ValueError("event_time_missing")
            key = (group, visitor)
            previous = seen_views.get(key)
            if previous is not None and 0 <= timestamp - previous < 60:
                continue
            seen_views[key] = timestamp
            groups[group]["lp_views"] += 1
            visitors[group].add(visitor)
        elif kind == "line_registration":
            field = "line_reregistrations" if event.get("repeat") is True else "line_registrations"
            groups[group][field] += 1
        else:
            field = {"hpb_click": "hpb_clicks", "line_click": "line_clicks"}.get(kind, kind)
            groups[group][field] += 1
        if kind in {"hpb_click", "line_click", "diagnosis_start"}:
            cta_visitors[group].add(visitor)

    seen_bookings = {}
    for booking in bookings:
        if not isinstance(booking, dict):
            raise ValueError("invalid_booking")
        if booking.get("is_test") is not False:
            continue
        bid = booking.get("booking_key")
        if not isinstance(bid, str) or not bid:
            raise ValueError("booking_identity_missing")
        # 同じ予約は最後の状態を採用する。キャンセル後の予約を有効数に残さない。
        seen_bookings[bid] = booking
    for booking in seen_bookings.values():
        group = classify(booking)
        if booking.get("status") == "cancelled":
            groups[group]["cancelled_bookings"] += 1
        elif booking.get("status") in {"confirmed", "visited"}:
            groups[group]["valid_bookings"] += 1
        else:
            issues.add("booking_status_unknown")

    result = {}
    for group, counts in sorted(groups.items()):
        row = dict(counts)
        views = counts["lp_views"]
        cta = len(cta_visitors[group] & visitors[group])
        row["unique_cta_visitors"] = cta
        row["unique_visitors"] = len(visitors[group])
        row["hpb_rate"] = ratio(counts["hpb_clicks"], views)
        row["diagnosis_rate"] = ratio(counts["diagnosis_complete"], views)
        row["cta_rate"] = ratio(cta, len(visitors[group]))
        row["exit_rate"] = None if not visitors[group] else 1 - cta / len(visitors[group])
        row["line_booking_rate"] = None
        result[group] = row
    return {"groups": result, "issues": sorted(issues)}


def srm_p_value(a, b):
    """50:50配分のカイ二乗検定（自由度1）。"""
    total = a + b
    if not total:
        return None
    chi = ((a - total / 2) ** 2 + (b - total / 2) ** 2) / (total / 2)
    return math.erfc(math.sqrt(chi / 2))


def decide(experiment):
    """設計書v1の判定基準。判定基準はテスト開始時に固定する。"""
    a, b = experiment["A"], experiment["B"]
    for arm in (a, b):
        for key in ("views", "conversions", "bookings"):
            value = arm.get(key)
            if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
                raise ValueError("invalid_experiment_metric")
    days = experiment.get("days", 0)
    if experiment.get("invalid") is True or experiment.get("measurement_gap_hours", 0) >= 24:
        return {"decision": "invalid", "reason": "measurement_or_page_error"}
    p = srm_p_value(a["views"], b["views"])
    if p is not None and p < 0.0005:
        return {"decision": "invalid", "reason": "sample_ratio_mismatch", "srm_p": p}
    if experiment.get("ads_changed_this_week") is True:
        return {"decision": "deferred", "reason": "ads_changed"}
    legacy = experiment.get("rule", "proposed") == "legacy"
    minimum_days = 14 if legacy else 7
    threshold = 0.5 if legacy else 0.2
    if days < minimum_days or (not legacy and (a["views"] < 400 or b["views"] < 400)):
        return {"decision": "continue" if days < 28 else "inconclusive", "reason": "insufficient_data"}
    ra, rb = ratio(a["conversions"], a["views"]), ratio(b["conversions"], b["views"])
    if ra is None or rb is None:
        return {"decision": "inconclusive", "reason": "rate_unavailable"}
    if ra == 0:
        return {"decision": "inconclusive", "reason": "baseline_zero"}
    lift = (rb - ra) / ra
    result = {"lift": lift, "srm_p": p}
    if lift <= -threshold:
        return dict(result, decision="lose", reason="below_threshold")
    if lift >= threshold:
        if b["bookings"] < a["bookings"]:
            return dict(result, decision="extend" if days < 28 else "inconclusive", reason="bookings_reversed")
        if experiment.get("first_test") is True:
            halves = experiment.get("half_lifts")
            if not isinstance(halves, list) or len(halves) != 2 or not all(isinstance(x, (int, float)) and x > 0 for x in halves):
                return dict(result, decision="extend" if days < 28 else "inconclusive", reason="inconsistent_halves")
        if experiment.get("guardrail_ok") is not True:
            return dict(result, decision="invalid", reason="guardrail_failed")
        return dict(result, decision="win", reason="criteria_met")
    if days >= 28:
        return dict(result, decision="tie", reason="maximum_duration")
    return dict(result, decision="continue", reason="difference_not_decisive")


def summarize_meta(rows):
    if rows is None:
        return {"status": "missing", "spend_jpy": None, "impressions": None, "clicks": None}
    spend = 0.0
    impressions = clicks = 0
    for row in rows:
        try:
            spend += float(row["spend"])
            impressions += int(row["impressions"])
            clicks += int(row["clicks"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("invalid_meta_row") from None
    return {"status": "ok", "spend_jpy": spend, "impressions": impressions, "clicks": clicks}


def youtube_scenarios(youtube, meta_views, meta_bookings, meta_cpa):
    views = sum(r["lp_views"] for r in youtube.values())
    direct = sum(r["direct_line_clicks"] for r in youtube.values())
    bookings = sum(r["valid_bookings"] for r in youtube.values())
    total = views + direct
    yt_rate = bookings / total if total and bookings else None
    ad_rate = ratio(meta_bookings, meta_views)
    scenarios = []
    for m in (1.0, 1.5, 2.0):
        predicted = None if yt_rate is None else m * meta_views * yt_rate
        scenarios.append({
            "multiplier": m,
            "estimated_bookings": predicted,
            "difference_from_ads": None if predicted is None or ad_rate is None else predicted - meta_views * ad_rate,
            "estimated_ad_value_jpy": None if predicted is None or meta_cpa is None else predicted * meta_cpa,
        })
    return {"lp_views": views, "direct_line_clicks": direct, "total_clicks": total,
            "valid_bookings": bookings, "booking_rate": yt_rate, "scenarios": scenarios}


def monitor_health(health):
    issues = []
    if health is None:
        return ["health_unavailable"]
    if health.get("delivering") and health.get("hours_without_lp_events", 0) >= 3:
        issues.append("lp_events_missing")
    capi = health.get("capi") or {}
    attempts = capi.get("attempts", 0)
    failures = capi.get("failures", 0)
    if attempts and failures / attempts > 0.05:
        issues.append("capi_failure_rate_high")
    if capi.get("consecutive_failures", 0) >= 3:
        issues.append("capi_consecutive_failures")
    if capi.get("supports_hashed_phone") is not True:
        issues.append("capi_hashed_phone_unsupported")
    if health.get("hpb_status") != 200:
        issues.append("hpb_link_unavailable")
    daily = health.get("daily_budget")
    spent = health.get("daily_spend")
    if daily and spent is not None and spent > daily * 1.25:
        issues.append("daily_spend_high")
    recent, baseline = health.get("hpb_cpa_3d"), health.get("hpb_cpa_14d")
    if recent is not None and baseline and recent > baseline * 2:
        issues.append("hpb_cpa_spike")
    return issues


def build_report(data, salonboard, weekday):
    measured = aggregate_events(data.get("events"), data.get("bookings"), data.get("known_youtube_contents"))
    groups = measured["groups"]
    meta = summarize_meta(data.get("meta_rows"))
    meta_groups = {k: v for k, v in groups.items() if k.startswith("meta:")}
    yt_groups = {k: v for k, v in groups.items() if k.startswith("youtube:")}
    meta_bookings = sum(v["valid_bookings"] for v in meta_groups.values())
    meta_views = sum(v["lp_views"] for v in meta_groups.values())
    meta_hpb = sum(v["hpb_clicks"] for v in meta_groups.values())
    spend = meta["spend_jpy"]
    meta["valid_bookings"] = meta_bookings
    meta["booking_cpa_jpy"] = ratio(spend, meta_bookings) if spend is not None else None
    meta["hpb_click_cpa_jpy"] = ratio(spend, meta_hpb) if spend is not None else None
    meta["link_cpc_jpy"] = ratio(spend, meta["clicks"]) if spend is not None else None

    issues = set(measured["issues"])
    issues.update(monitor_health(data.get("health")))
    if meta["status"] != "ok":
        issues.add("meta_data_missing")
    if salonboard.get("status") != "ok":
        issues.add("salonboard_incomplete")

    decisions = {}
    for name, experiment in sorted((data.get("experiments") or {}).items()):
        channel = experiment.get("channel")
        if channel not in {"meta", "youtube"}:
            raise ValueError("invalid_experiment_channel")
        item = dict(experiment)
        if channel == "meta" and "salonboard_incomplete" in issues:
            # 予約データが不完全なときは勝者を決めない。
            decisions[name] = {"channel": channel, "decision": "deferred", "reason": "salonboard_incomplete"}
            continue
        if channel == "youtube" and ("salonboard_incomplete" in issues or "attribution_not_forwarded" in issues):
            decisions[name] = {"channel": channel, "decision": "deferred", "reason": "measurement_incomplete"}
            continue
        decisions[name] = dict(decide(item), channel=channel)

    proposals = []
    def propose(priority, target, action, reason, day=None, approval=False):
        proposals.append({
            "priority": priority, "target": target, "action": action, "reason": reason,
            "planned_day": day, "requires_owner_approval": approval,
            "status": "proposal_only",
        })

    for issue in sorted(issues):
        target = "salonboard" if issue == "salonboard_incomplete" else "measurement"
        propose(1, target, "計測・取得元を確認し、修正案を1件作る", issue)

    for name, result in decisions.items():
        target = "youtube_lp" if result["channel"] == "youtube" else "meta_lp"
        decision = result["decision"]
        if decision == "win":
            propose(2, target, "勝利案の採用PRを準備する", name, "Wednesday", True)
        elif decision == "lose":
            propose(3, target, "現行を維持し、結果を学習記録へ残して次の1要素を検討する", name, "Wednesday")
        elif decision == "tie":
            propose(3, target, "よりシンプルな案を残す候補として提示する", name, "Wednesday", True)
        elif decision == "invalid":
            propose(1, target, "テストを無効として原因を修正し、修正後に計測をやり直す", name)
        elif decision in {"extend", "inconclusive"}:
            propose(3, target, "テストを延長するか、条件を見直す", name)

    cpa = meta["booking_cpa_jpy"]
    if cpa is not None and cpa > 5000:
        propose(3, "meta_ads", "広告とLPの訴求を照合し、変更する要素を1つ選ぶ", "booking_cpa_above_target", "Monday")
    if meta["status"] == "ok" and spend >= 1500 and meta_hpb == 0:
        propose(2, "meta_ads", "広告停止の候補として確認する", "spend_without_hpb_click", "Monday", True)

    for group, row in yt_groups.items():
        if row["lp_views"] >= 400 and row["exit_rate"] is not None and row["exit_rate"] > 0.9:
            propose(3, "youtube_lp", "動画の内容と下LPの最初の画面をそろえる案を1つ作る", group, "Wednesday")

    proposals.sort(key=lambda p: (p["priority"], p["target"], p["action"]))
    cadence = {0: "ads", 1: "budget", 2: "lp"}.get(weekday, "daily_monitoring")
    creative = [p for p in proposals if p["target"] in {"meta_lp", "youtube_lp", "meta_ads"}]
    next_hypothesis = None
    if creative:
        selected = creative[0]
        next_hypothesis = {
            "target": selected["target"],
            "hypothesis": selected["action"],
            "change_limit": 1,
            "producer": "Claude Opus",
            "required_checks": ["provenance.json or opus-*-audit.json", "STANDARD_QC_FLOW_v2 >= 80", "mandatory_ng = 0", "diff_check completed"],
        }
    scenarios = youtube_scenarios(yt_groups, meta_views, meta_bookings, cpa)
    scenarios["status"] = "eligible" if data.get("youtube_weeks", 0) >= 4 and scenarios["lp_views"] >= 400 else "reference_only"
    return {
        "cadence": cadence,
        "meta_ads": meta,
        "meta_lp": meta_groups,
        "youtube_lp": yt_groups,
        "youtube_scenarios": scenarios,
        "experiments": decisions,
        "issues": sorted(issues),
        "proposals": proposals,
        "next_hypothesis": next_hypothesis,
    }
