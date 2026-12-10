"""Fetch last-7-day GA4 metrics via Google Analytics Data API."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List


def fetch_ga4_summary() -> Dict[str, Any]:
    """Return 7-day GA4 sessions, users, pageviews, promo clicks, and top pages."""
    default: Dict[str, Any] = {
        "sessions_7d": 0,
        "users_7d": 0,
        "pageviews_7d": 0,
        "promo_clicks_7d": 0,
        "top_pages": [],
    }
    property_id = os.environ.get("GA4_PROPERTY_ID", "").strip()
    sa_raw = os.environ.get("GA4_SERVICE_ACCOUNT_JSON", "").strip()
    if not property_id or not sa_raw:
        return default

    try:
        from google.analytics.data_v1beta import BetaAnalyticsDataClient
        from google.analytics.data_v1beta.types import DateRange, Dimension, Metric, RunReportRequest
        from google.oauth2 import service_account

        creds = service_account.Credentials.from_service_account_info(json.loads(sa_raw))
        client = BetaAnalyticsDataClient(credentials=creds)
        prop = f"properties/{property_id}"

        totals_req = RunReportRequest(
            property=prop,
            date_ranges=[DateRange(start_date="7daysAgo", end_date="today")],
            metrics=[
                Metric(name="sessions"),
                Metric(name="totalUsers"),
                Metric(name="screenPageViews"),
            ],
        )
        totals_res = client.run_report(totals_req)
        if totals_res.rows:
            vals = totals_res.rows[0].metric_values
            default["sessions_7d"] = int(vals[0].value or 0)
            default["users_7d"] = int(vals[1].value or 0)
            default["pageviews_7d"] = int(vals[2].value or 0)

        pages_req = RunReportRequest(
            property=prop,
            date_ranges=[DateRange(start_date="7daysAgo", end_date="today")],
            dimensions=[Dimension(name="pagePath")],
            metrics=[Metric(name="screenPageViews"), Metric(name="sessions")],
            limit=10,
        )
        pages_res = client.run_report(pages_req)
        top_pages: List[Dict[str, Any]] = []
        for row in pages_res.rows:
            top_pages.append(
                {
                    "path": row.dimension_values[0].value,
                    "views": int(row.metric_values[0].value or 0),
                    "sessions": int(row.metric_values[1].value or 0),
                }
            )
        default["top_pages"] = top_pages
        return default
    except Exception as exc:
        print(f"[fetch_ga4_metrics] Skipped GA4 query: {exc}")
        return default
