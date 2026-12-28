#!/usr/bin/env python3
"""Meta広告の読み取り専用取得。予算や配信設定は変更しない。"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

def collect(since, until):
    token = os.environ.get("META_ADS_TOKEN", "")
    version = os.environ.get("META_GRAPH_API_VERSION", "")
    account = os.environ.get("META_AD_ACCOUNT_ID", "").strip()
    if not token or not re.fullmatch(r"v[0-9]+\.[0-9]+", version) or not re.fullmatch(r"act_[0-9]+", account):
        raise RuntimeError("meta_configuration_missing")
    params = {
        "level": "ad",
        "fields": "date_start,date_stop,campaign_id,adset_id,ad_id,spend,impressions,clicks,actions",
        "time_increment": "1",
        "time_range": json.dumps({"since": since, "until": until}),
        "limit": "100",
    }
    rows = []
    for _ in range(100):
        url = f"https://graph.facebook.com/{version}/{account}/insights?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                body = json.load(res)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"meta_read_http_{e.code}") from None
        except (urllib.error.URLError, TimeoutError):
            raise RuntimeError("meta_read_connection_error") from None
        rows.extend(body.get("data", []))
        paging = body.get("paging") or {}
        if not paging.get("next"):
            return rows
        after = (paging.get("cursors") or {}).get("after")
        if not after:
            raise RuntimeError("meta_pagination_error")
        params["after"] = after
    raise RuntimeError("meta_pagination_limit")
