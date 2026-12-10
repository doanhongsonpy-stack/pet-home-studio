"""Every-2-days retention optimizer: inspects top-performing Reels per channel -> data/winning_strategy.json."""

from __future__ import annotations

import os
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List

from composio_fb import ComposioFacebookClient
from config import (
    CHANNELS_JSON,
    POSTED_HISTORY_JSON,
    WINNING_STRATEGY_JSON,
    load_json,
    save_json,
)
from gemini_client import GeminiClient
from render_reel import LAYOUT_STYLES


def run_optimization() -> None:
    channels = load_json(CHANNELS_JSON, {}).get("channels", [])
    history: List[Dict[str, Any]] = load_json(POSTED_HISTORY_JSON, [])
    strategy = load_json(WINNING_STRATEGY_JSON, {"channels": {}})

    fb = ComposioFacebookClient()
    gemini = GeminiClient()

    by_channel: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for item in history:
        if item.get("mode") == "reel":
            by_channel[item.get("channel", "")].append(item)

    for ch in channels:
        if ch.get("mode") != "reel":
            continue
        code = ch["code"]
        page_id = os.environ.get(ch.get("page_id_env", ""), "").strip()
        recent = by_channel.get(code, [])[-15:]

        metrics_rows: List[Dict[str, Any]] = []
        if fb.is_configured() and page_id and recent:
            for item in recent[-6:]:
                post_id = item.get("composite_post_id", "")
                if not post_id:
                    continue
                try:
                    res = fb.execute_action(
                        "FACEBOOK_GET_POST_INSIGHTS",
                        {
                            "object_id": post_id,
                            "metric": "post_video_avg_time_watched,post_video_views",
                        },
                    )
                    metrics_rows.append(
                        {
                            "layout": item.get("layout", "split_headline"),
                            "insights": res.get("data", {}),
                        }
                    )
                except Exception:
                    continue

        cur = strategy.setdefault("channels", {}).get(
            code,
            {"preferred_layout": "split_headline", "hook_style": "question", "avg_retention_pct": 0.0},
        )
        if gemini.has_keys() and metrics_rows:
            try:
                rec = gemini.generate_json(
                    f"Analyze Reel retention telemetry for channel {ch['name']} ({code}).\n"
                    f"Available layouts: {', '.join(LAYOUT_STYLES)}.\n"
                    f"Telemetry: {metrics_rows}\n"
                    f'Return JSON: {{"preferred_layout": "...", "hook_style": "...", "avg_retention_pct": 0.0}}',
                    max_output_tokens=1024,
                    temperature=0.2,
                )
                if rec.get("preferred_layout") in LAYOUT_STYLES:
                    cur["preferred_layout"] = rec["preferred_layout"]
                if rec.get("hook_style"):
                    cur["hook_style"] = rec["hook_style"]
                cur["avg_retention_pct"] = float(rec.get("avg_retention_pct", cur.get("avg_retention_pct", 0.0)))
            except Exception:
                pass
        strategy["channels"][code] = cur

    strategy["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    save_json(WINNING_STRATEGY_JSON, strategy)
    print(f"[analyze_top3] Updated winning_strategy.json at {strategy['updated_at']}.")


if __name__ == "__main__":
    run_optimization()
