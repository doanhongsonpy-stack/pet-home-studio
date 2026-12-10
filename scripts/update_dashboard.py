"""Aggregate Studio & GA4 telemetry into data/dashboard_data.json + optional Telegram digest."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List

from config import (
    BLUESKY_POSTED_JSON,
    CHANNELS_JSON,
    DASHBOARD_DATA_JSON,
    DATA_DIR,
    PINTEREST_POSTED_JSON,
    POSTED_HISTORY_JSON,
    VISUAL_AUDIT_JSON,
    WINNING_STRATEGY_JSON,
    load_json,
    save_json,
    send_telegram_alert,
)
from fetch_ga4_metrics import fetch_ga4_summary


def update_dashboard(notify: bool = False) -> Dict[str, Any]:
    channels = load_json(CHANNELS_JSON, {}).get("channels", [])
    history: List[Dict[str, Any]] = load_json(POSTED_HISTORY_JSON, [])
    pins: List[Dict[str, Any]] = load_json(PINTEREST_POSTED_JSON, [])
    bsky: List[Dict[str, Any]] = load_json(BLUESKY_POSTED_JSON, [])
    replied: List[str] = load_json(DATA_DIR / "replied_comments.json", [])
    strategy = load_json(WINNING_STRATEGY_JSON, {}).get("channels", {})

    counts = Counter(h.get("channel") for h in history)
    reels_total = sum(1 for h in history if h.get("mode") == "reel")
    photos_total = sum(1 for h in history if h.get("mode") == "photo_post")

    ch_rows = []
    for ch in channels:
        code = ch["code"]
        ch_rows.append(
            {
                "code": code,
                "name": ch["name"],
                "mode": ch["mode"],
                "voice": ch.get("voice"),
                "posts_count": counts.get(code, 0),
                "preferred_layout": strategy.get(code, {}).get("preferred_layout", "-"),
            }
        )

    ga4 = fetch_ga4_summary()
    visual_report = load_json(VISUAL_AUDIT_JSON, {})
    visual_qa = None
    if isinstance(visual_report, dict) and visual_report:
        totals = visual_report.get("totals") or {}
        visual_qa = {
            "checked_at": visual_report.get("checked_at", ""),
            "status": visual_report.get("status", "unknown"),
            "pages_audited": int(totals.get("pages_audited", 0)),
            "broken_images": int(totals.get("broken_images", 0)),
            "fallback_images": int(totals.get("fallback_images", 0)),
            "console_and_network_errors": int(totals.get("console_and_network_errors", 0)),
            "mobile_overflow_pages": int(totals.get("mobile_overflow_pages", 0)),
        }
    payload = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": {
            "total_reels_posted": reels_total,
            "total_photo_posts": photos_total,
            "total_pins_posted": len(pins),
            "total_bluesky_posted": len(bsky),
            "total_replies_sent": len(replied),
        },
        "channels": ch_rows,
        "ga4": ga4,
    }
    if visual_qa is not None:
        payload["visual_qa"] = visual_qa
    save_json(DASHBOARD_DATA_JSON, payload)

    if notify:
        send_telegram_alert(
            f"[Cozy Home Dispatch Studio]\n"
            f"Reels: {reels_total} | EHD Photos: {photos_total} | Pins: {len(pins)} | Bluesky: {len(bsky)}\n"
            f"GA4 7d: {ga4['sessions_7d']} sessions / {ga4['pageviews_7d']} views"
        )
    print(f"[update_dashboard] Updated {DASHBOARD_DATA_JSON.name}.")
    return payload


if __name__ == "__main__":
    update_dashboard(notify=False)
