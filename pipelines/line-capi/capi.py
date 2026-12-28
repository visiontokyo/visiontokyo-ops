#!/usr/bin/env python3
"""CAPIの正規化とテスト送信。既定は通信しないドライラン。"""
import hashlib
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.request

def normalize_japanese_phone(value):
    if not isinstance(value, str):
        return None
    s = unicodedata.normalize("NFKC", value).strip().lower()
    s = re.sub(r"^\+81\s*\(0\)", "+81", s)
    s = re.sub(r"[\s\-‐‑‒–—―ー−().]", "", s)
    if s.startswith("+81"):
        rest = s[3:]
    elif s.startswith("0081"):
        rest = s[4:]
    elif s.startswith("81"):
        rest = s[2:]
    elif s.startswith("0"):
        rest = s[1:]
    else:
        return None
    if not re.fullmatch(r"[1-9][0-9]{8,9}", rest):
        return None
    return "81" + rest

def sha256(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def hash_phone(value):
    normalized = normalize_japanese_phone(value)
    return sha256(normalized.strip().lower()) if normalized else None

def line_event_id(event_name, subject_key):
    return f"vt:{event_name}:{sha256(subject_key)[:32]}"

def salonboard_event_id(event_name, reservation_id):
    prefix = {"Schedule": "sb_schedule_", "Purchase": "sb_purchase_"}
    if event_name not in prefix:
        raise ValueError("unsupported_event")
    if not isinstance(reservation_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", reservation_id):
        raise ValueError("invalid_reservation_id")
    return prefix[event_name] + reservation_id

def build_event(*, event_name, event_id, event_time, phone, action_source, suppressed, now=None):
    """suppressed は除外台帳の判定結果。判定不能なら送信しない。"""
    if suppressed is not False:
        return None, "excluded_or_unknown"
    if event_name not in {"CompleteRegistration", "Lead", "Schedule", "Purchase"}:
        raise ValueError("unsupported_event")
    now = int(time.time()) if now is None else int(now)
    if not isinstance(event_time, int) or isinstance(event_time, bool):
        return None, "held_missing_time"
    if event_time > now:
        return None, "future_time"
    if now - event_time >= 7 * 86400 - 3600:
        return None, "expired"
    ph = hash_phone(phone)
    if not ph:
        return None, "waiting_phone"
    return {
        "event_name": event_name,
        "event_time": event_time,
        "event_id": event_id,
        "action_source": action_source,
        "user_data": {"ph": [ph], "country": [sha256("jp")]},
    }, "ready"

def send_test(events):
    """架空データのテスト専用。テストコードなしでは送信しない。"""
    token = os.environ.get("META_LINE_CAPI_TEST_TOKEN", "")
    code = os.environ.get("VT_LINE_CAPI_TEST_EVENT_CODE", "")
    version = os.environ.get("META_GRAPH_API_VERSION", "")
    pixel = os.environ.get("META_PIXEL_ID", "").strip()
    if not re.fullmatch(r"[0-9]+", pixel):
        raise RuntimeError("test_configuration_missing")
    if not token or not code or not re.fullmatch(r"v[0-9]+\.[0-9]+", version):
        raise RuntimeError("test_configuration_missing")
    if not events:
        raise RuntimeError("no_test_events")
    payload = {"data": events, "test_event_code": code}
    req = urllib.request.Request(
        f"https://graph.facebook.com/{version}/{pixel}/events",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            body = json.load(res)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"meta_test_http_{e.code}") from None
    except (urllib.error.URLError, TimeoutError):
        raise RuntimeError("meta_test_result_unknown") from None
    received = body.get("events_received")
    if received != len(events):
        raise RuntimeError("meta_test_count_mismatch")
    return {"events_received": received}


def init_ledger(connection):
    """制限された環境のSQLite台帳。個人情報は保存しない。"""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS capi_ledger ("
        "event_id TEXT PRIMARY KEY, event_name TEXT NOT NULL, status TEXT NOT NULL)"
    )
    connection.commit()


def prepare_unique(connection, events):
    """event_idの一意制約で重複を除き、未登録イベントだけを保留登録する。"""
    prepared = []
    duplicates = 0
    with connection:
        for event in events:
            eid = event.get("event_id")
            if not isinstance(eid, str) or not eid:
                raise ValueError("event_id_missing")
            cursor = connection.execute(
                "INSERT OR IGNORE INTO capi_ledger (event_id, event_name, status) VALUES (?, ?, ?)",
                (eid, event["event_name"], "prepared"),
            )
            if cursor.rowcount == 1:
                prepared.append(event)
            else:
                duplicates += 1
    return prepared, duplicates


def prepare_booking_event(connection, booking, normalize=None, now=None):
    """予約5項目がそろった有効予約だけからScheduleイベントを準備する。"""
    if booking.get("status") == "cancelled":
        return None, "cancelled"
    fields = ("stylist", "start", "name_kana", "tel", "coupon_name")
    if any(not isinstance(booking.get(k), str) or not booking[k].strip() for k in fields):
        return None, "held_missing_booking_fields"
    event, state = build_event(
        event_name="Schedule",
        event_id=line_event_id("Schedule", "salonboard:" + str(booking.get("booking_key", ""))),
        event_time=booking.get("event_time"),
        phone=booking["tel"],
        action_source="system_generated",
        suppressed=booking.get("suppressed"),
        now=now,
    )
    if not booking.get("booking_key"):
        return None, "held_missing_booking_key"
    if event is None:
        return None, state
    prepared, _ = prepare_unique(connection, [event])
    return (prepared[0], "ready") if prepared else (None, "duplicate")
