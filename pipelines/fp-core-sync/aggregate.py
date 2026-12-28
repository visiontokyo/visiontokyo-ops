#!/usr/bin/env python3
"""共通データベース共有用の集計データ検査。個人単位の項目は拒否する。"""
import os
from datetime import date

ALLOWED = {
    "project_code", "date_jst", "category", "ad_id", "lp_variant_id",
    "spend_jpy", "impressions", "clicks", "lp_views", "lp_page_views",
    "hpb_clicks", "line_registrations", "dm", "bookings", "cancellations",
    "valid_bookings", "sales_jpy", "data_status",
}
METRICS = ALLOWED - {"project_code", "date_jst", "category", "ad_id", "lp_variant_id", "data_status"}

def project_code(dry_run=False):
    value = os.environ.get("FP_CORE_PROJECT_CODE", "").strip()
    if not value and dry_run:
        return "synthetic-project"
    if not value:
        raise RuntimeError("project_configuration_missing")
    return value

def validate_aggregate(row, dry_run=False):
    if not isinstance(row, dict) or set(row) != ALLOWED:
        raise ValueError("aggregate_fields_not_allowed")
    if row["project_code"] != project_code(dry_run):
        raise ValueError("invalid_project")
    date.fromisoformat(row["date_jst"])
    if row["category"] not in {"site_daily_total", "ad_daily", "ad_lp_daily", "youtube_lp_daily"}:
        raise ValueError("invalid_category")
    if row["data_status"] not in {"complete", "provisional", "partial", "provisional_partial", "missing"}:
        raise ValueError("invalid_status")
    import re
    for key in ("ad_id", "lp_variant_id"):
        if not isinstance(row[key], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", row[key]):
            raise ValueError("invalid_management_id")
    for key in METRICS:
        value = row[key]
        if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
            raise ValueError("invalid_metric")
    return dict(row)

def unique_key(row):
    return tuple(row[k] for k in ("project_code", "date_jst", "category", "ad_id", "lp_variant_id"))
