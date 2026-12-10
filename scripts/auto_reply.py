"""Automated 4h Page Comment Reply: paginated FACEBOOK_LIST_MANAGED_PAGES (limit=100) + sentiment filter."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from composio_fb import ComposioFacebookClient
from config import DATA_DIR, load_json, save_json
from gemini_client import GeminiClient

REPLIED_LOG_JSON = DATA_DIR / "replied_comments.json"


def run_auto_reply() -> int:
    fb = ComposioFacebookClient()
    gemini = GeminiClient()
    if not fb.is_configured() or not gemini.has_keys():
        print("[auto_reply] Missing COMPOSIO_API_KEY or Gemini API keys; skipping.")
        return 0

    # Mandatory Guard: paginated call with limit=100 + after_cursor loop
    pages = fb.list_managed_pages_paginated()
    replied_ids: List[str] = load_json(REPLIED_LOG_JSON, [])
    seen = set(replied_ids)
    replies_sent = 0

    for page in pages:
        page_id = str(page.get("id") or "")
        page_name = page.get("name") or "Cozy Home Dispatch"
        if not page_id:
            continue

        try:
            posts_res = fb.execute_action(
                "FACEBOOK_GET_PAGE_POSTS", {"page_id": page_id, "limit": 10}
            )
            posts = posts_res.get("data", {}).get("data") or []
        except Exception:
            continue

        for post in posts:
            post_id = str(post.get("id") or "")
            if not post_id:
                continue
            try:
                c_res = fb.execute_action(
                    "FACEBOOK_GET_POST_COMMENTS",
                    {"object_id": post_id, "page_id": page_id, "limit": 25},
                )
                comments = c_res.get("data", {}).get("data") or []
            except Exception:
                continue

            for comment in comments:
                cid = str(comment.get("id") or "")
                author_id = str((comment.get("from") or {}).get("id") or "")
                text = (comment.get("message") or "").strip()
                if not cid or cid in seen or author_id == page_id or not text:
                    continue

                prompt = f"""You manage the U.S. lifestyle Facebook Page "{page_name}".
Reader comment: "{text}"

Classify whether this comment is safe and friendly to reply to, or negative/hostile/spam (which MUST be skipped).
If safe, write a warm, concise 1-2 sentence reply as the Page.
Return JSON:
{{
  "should_reply": true/false,
  "sentiment": "positive" | "question" | "neutral" | "negative" | "spam",
  "reply_text": "..."
}}"""
                try:
                    verdict = gemini.generate_json(prompt, max_output_tokens=1024, temperature=0.3)
                    seen.add(cid)
                    replied_ids.append(cid)

                    if not verdict.get("should_reply") or verdict.get("sentiment") in ("negative", "spam"):
                        continue

                    reply_msg = (verdict.get("reply_text") or "").strip()
                    if reply_msg:
                        fb.reply_to_comment_as_page(page_id=page_id, comment_id=cid, message=reply_msg)
                        replies_sent += 1
                except Exception:
                    continue

    save_json(REPLIED_LOG_JSON, replied_ids[-5000:])
    print(
        f"[auto_reply] Scanned {len(pages)} managed pages at {datetime.now(timezone.utc).isoformat()}; "
        f"sent {replies_sent} replies."
    )
    return replies_sent


if __name__ == "__main__":
    run_auto_reply()
