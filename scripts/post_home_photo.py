"""Page #6 (ehd - Everyday Home Dispatch) Photo Post with 7-day clean warmup & Day-7 Graph API unlock."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List

import requests

from composio_fb import (
    ComposioFacebookClient,
    build_utm_article_url,
    format_composite_post_id,
    unlock_page_website_graph_api,
)
from config import (
    CHANNELS_JSON,
    EHD_STATE_JSON,
    NEWS_FEED_JSON_URL,
    POSTED_HISTORY_JSON,
    SITE_URL,
    load_json,
    save_json,
)
from gemini_client import GeminiClient


def _days_since_warmup_start(state: Dict[str, Any]) -> int:
    started = state.get("warmup_started_at")
    if not started:
        return 0
    dt = datetime.fromisoformat(started.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - dt).days


def run_home_photo_dispatch() -> bool:
    channels = load_json(CHANNELS_JSON, {}).get("channels", [])
    ehd = next((c for c in channels if c.get("code") == "ehd"), None)
    if not ehd or not ehd.get("enabled"):
        return False

    state = load_json(
        EHD_STATE_JSON,
        {
            "warmup_started_at": None,
            "website_unlocked": False,
            "unlocked_at": None,
            "posts_count": 0,
        },
    )
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not state.get("warmup_started_at"):
        state["warmup_started_at"] = now_iso

    warmup_days = int(ehd.get("warmup_days", 7))
    elapsed_days = _days_since_warmup_start(state)

    page_id = os.environ.get(ehd.get("page_id_env", "FB_PAGE_ID_EHD"), "").strip()
    page_token = os.environ.get(ehd.get("page_token_env", "FB_PAGE_TOKEN_EHD"), "").strip()

    # On Day 7+, unlock Page website via Graph API if not yet unlocked
    if elapsed_days >= warmup_days and not state.get("website_unlocked"):
        unlocked = unlock_page_website_graph_api(page_id, page_token, SITE_URL)
        if unlocked or not page_token:
            state["website_unlocked"] = bool(unlocked)
            if unlocked:
                state["unlocked_at"] = now_iso
                print(f"[post_home_photo] Day {elapsed_days}: unlocked website for ehd via Graph API.")

    history: List[Dict[str, Any]] = load_json(POSTED_HISTORY_JSON, [])
    posted_ids = {h.get("article_id") for h in history if h.get("channel") == "ehd"}

    articles = requests.get(NEWS_FEED_JSON_URL, timeout=20).json().get("articles", [])
    candidate = next(
        (a for a in articles if a.get("id") not in posted_ids),
        None,
    )
    if not candidate:
        save_json(EHD_STATE_JSON, state)
        print("[post_home_photo] No fresh article for ehd.")
        return False

    gemini = GeminiClient()
    if not gemini.has_keys():
        save_json(EHD_STATE_JSON, state)
        print("[post_home_photo] No Gemini API keys configured.")
        return False

    prompt = f"""Write a warm, conversational U.S. Facebook Photo Post caption for "{ehd['name']}".
Topic: {candidate['title']}
Notes: {candidate.get('excerpt', '')}
Rules:
- NO URLs, NO links, NO 'link in bio/comments' during clean warmup.
- 2-4 crisp sentences giving one genuinely useful household/pet tip + 1 engaging question.
Return JSON: {{"caption": "..."}}"""

    res = gemini.generate_json(prompt, max_output_tokens=1024, temperature=0.5)
    caption = res["caption"].strip()

    fb = ComposioFacebookClient()
    post_id = ""
    if fb.is_configured() and page_id:
        pub = fb.publish_photo_post(page_id, candidate["image_url"], caption)
        post_id = str(pub.get("data", {}).get("id") or pub.get("post_id") or "")

        # Strictly drop first-comment UTM link ONLY after 7-day clean warmup & website unlock
        if post_id and elapsed_days >= warmup_days and state.get("website_unlocked"):
            utm_url = build_utm_article_url(
                candidate["url"], ehd["utm_source"], f"photo_{candidate['id']}"
            )
            fb.post_first_comment_utm(
                page_id=page_id,
                post_id=post_id,
                message=f"Full printable checklist & source notes: {utm_url}",
            )

    state["posts_count"] = int(state.get("posts_count", 0)) + 1
    save_json(EHD_STATE_JSON, state)

    history.append(
        {
            "channel": "ehd",
            "mode": "photo_post",
            "article_id": candidate["id"],
            "warmup_day": elapsed_days,
            "link_comment_dropped": bool(elapsed_days >= warmup_days and state.get("website_unlocked")),
            "composite_post_id": format_composite_post_id(page_id, post_id) if post_id else "",
            "posted_at": now_iso,
        }
    )
    save_json(POSTED_HISTORY_JSON, history[-2000:])
    print(f"[post_home_photo] Published ehd photo post (warmup day {elapsed_days}).")
    return True


if __name__ == "__main__":
    run_home_photo_dispatch()
