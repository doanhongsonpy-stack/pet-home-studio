"""Monitor cozyhomedispatch.com endpoints every 2h and send Telegram alert on failure."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, List

import requests

from config import SITE_URL, WEB_HEALTH_JSON, save_json, send_telegram_alert

ENDPOINTS = (
    "/",
    "/pet.html",
    "/home.html",
    "/sitemap.xml",
    "/news-sitemap.xml",
    "/feed.xml",
    "/data/news.json",
)


def check_web_health() -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []
    failures: List[str] = []

    for path in ENDPOINTS:
        url = f"{SITE_URL}{path}"
        start = time.perf_counter()
        try:
            resp = requests.get(url, timeout=15)
            latency_ms = int((time.perf_counter() - start) * 1000)
            ok = resp.status_code == 200 and len(resp.content) > 50
            results.append(
                {
                    "url": url,
                    "status_code": resp.status_code,
                    "latency_ms": latency_ms,
                    "ok": ok,
                }
            )
            if not ok:
                failures.append(f"{url} -> HTTP {resp.status_code}")
        except Exception as exc:
            latency_ms = int((time.perf_counter() - start) * 1000)
            results.append(
                {
                    "url": url,
                    "status_code": 0,
                    "latency_ms": latency_ms,
                    "ok": False,
                    "error": str(exc)[:150],
                }
            )
            failures.append(f"{url} -> {exc}")

    overall = "healthy" if not failures else "degraded"
    payload = {
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "overall_status": overall,
        "endpoints": results,
    }
    save_json(WEB_HEALTH_JSON, payload)

    if failures:
        send_telegram_alert(
            "[ALERT] Cozy Home Dispatch Web Health Degraded:\n" + "\n".join(failures)
        )
    print(f"[update_web_health] Status: {overall} ({len(results)} endpoints checked).")
    return payload


if __name__ == "__main__":
    check_web_health()
