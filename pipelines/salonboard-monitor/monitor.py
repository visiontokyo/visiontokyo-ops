#!/usr/bin/env python3
"""SALON BOARD引き継ぎ項目と更新時刻の監視。値は結果に含めない。"""
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
FIELDS = ("stylist", "start", "name_kana", "tel", "coupon_name")

def parse_time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=JST)
    return dt.astimezone(JST)

def check_holds(rows, normalize_phone):
    if not isinstance(rows, list):
        raise ValueError("holds_unavailable")
    counts = {field: 0 for field in FIELDS}
    checked = 0
    incomplete = 0
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid_hold")
        if row.get("status") != "held":
            continue
        checked += 1
        missing = set()
        for field in FIELDS:
            value = row.get(field)
            if not isinstance(value, str) or not value.strip():
                missing.add(field)
        if "tel" not in missing and not normalize_phone(row["tel"]):
            missing.add("tel")
        if "start" not in missing:
            try:
                datetime.strptime(row["start"], "%Y-%m-%dT%H:%M")
            except ValueError:
                missing.add("start")
        for field, flag in (
            ("tel", "missing_phone"),
            ("name_kana", "missing_name"),
            ("coupon_name", "missing_coupon"),
        ):
            if row.get(flag) is True:
                missing.add(field)
        for field in missing:
            counts[field] += 1
        if missing:
            incomplete += 1
    return {"checked": checked, "incomplete": incomplete, "missing_by_field": counts}

def check_freshness(last_source_update, now, max_age_hours=26):
    """書き出し時刻ではなく、元データを正常に取得した時刻で判定する。"""
    dt = parse_time(last_source_update)
    if dt is None:
        return "missing"
    if now.tzinfo is None:
        raise ValueError("timezone_required")
    age = now - dt
    if age < -timedelta(minutes=5):
        return "future_time"
    if age > timedelta(hours=max_age_hours):
        return "stale"
    return "ok"

def inspect_snapshot(snapshot, normalize_phone, now):
    if not isinstance(snapshot, dict):
        return {"status": "missing", "issues": ["snapshot_missing"]}
    issues = []
    try:
        holds = check_holds(snapshot.get("holds"), normalize_phone)
    except ValueError:
        holds = None
        issues.append("holds_unavailable")
    if holds and holds["incomplete"]:
        issues.append("missing_booking_fields")
    freshness = {}
    sources = snapshot.get("last_successful_fetch") or {}
    for source in ("booking_history", "HPB_予約一覧", "salonboard_csv"):
        freshness[source] = check_freshness(sources.get(source), now)
        if freshness[source] != "ok":
            issues.append(f"{source}:{freshness[source]}")
    return {
        "status": "alert" if issues else "ok",
        "issues": issues,
        "holds": holds,
        "freshness": freshness,
    }

def monitor_with_refetch(fetch, refetch, normalize_phone, now_fn, attempts=3):
    """読み取りと、承認済みの再取得処理だけを呼ぶ。予約の新規登録はしない。"""
    result = None
    for attempt in range(attempts):
        try:
            snapshot = fetch()
            result = inspect_snapshot(snapshot, normalize_phone, now_fn())
        except PermissionError:
            return {"status": "alert", "issues": ["authentication_required"], "attempts": attempt + 1}
        except Exception:
            result = {"status": "alert", "issues": ["fetch_failed"]}
        if result["status"] == "ok":
            return dict(result, attempts=attempt + 1)
        if attempt + 1 < attempts:
            try:
                refetch()
            except PermissionError:
                return dict(result, issues=result["issues"] + ["authentication_required"], attempts=attempt + 1)
            except Exception:
                pass
    return dict(result, attempts=attempts)
