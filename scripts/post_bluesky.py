"""Bluesky Publisher: staggered 6 posts/day via AT Protocol with MD5 dedup & self-learning hooks."""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from typing import Any, Dict, List
from urllib.parse import urlencode

import requests

from config import (
    BLUESKY_POSTED_JSON,
    NEWS_FEED_JSON_URL,
    WINNING_STRATEGY_JSON,
    load_json,
    save_json,
)
from gemini_client import GeminiClient

BSKY_API = "https://bsky.social/xrpc"


def _create_session(handle: str, app_password: str) -> Dict[str, str]:
    resp = requests.post(
        f"{BSKY_API}/com.atproto.server.createSession",
        json={"identifier": handle, "password": app_password},
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()


def _prioritize_articles(
    articles: List[Dict[str, Any]], seen_md5: set[str], top_categories: List[str]
) -> List[Dict[str, Any]]:
    fresh = []
    for art in articles:
        digest = hashlib.md5(art["url"].encode("utf-8")).hexdigest()
        if digest not in seen_md5:
            fresh.append((art, digest))
    if not top_categories:
        return [a for a, _ in fresh]
    cat_rank = {c: idx for idx, c in enumerate(top_categories)}
    fresh.sort(key=lambda pair: cat_rank.get(pair[0].get("category", ""), 99))
    return [a for a, _ in fresh]


def _compose_post_text(
    art: Dict[str, Any], utm_url: str, bsky_strat: Dict[str, Any], gemini: GeminiClient
) -> str:
    cat = art.get("category", "pet")
    best_tags = bsky_strat.get("best_hashtags") or (
        ["#PetSafety", "#Dogs", "#Cats"] if cat == "pet" else ["#HomeTips", "#CleanHome"]
    )
    tag_str = " ".join(str(t).strip() for t in best_tags[:3])
    angles = bsky_strat.get("winning_angles") or ["actionable_tip"]
    hook_template = bsky_strat.get("hook_template", "")

    lead = art["title"]
    excerpt = art.get("excerpt", "")[:110]

    if gemini.has_keys():
        try:
            prompt = f"""Write 1 punchy Bluesky post lead (max 145 characters, U.S. English, no hashtags, no URLs) for this article.
Winning angle: {angles[0]}
Hook pattern reference: {hook_template}
Title: {art['title']}
Summary: {art.get('excerpt', '')[:200]}
Return JSON: {{"lead": "..."}}"""
            res = gemini.generate_json(prompt, max_output_tokens=256, temperature=0.5)
            candidate_lead = (res.get("lead") or "").strip()
            if candidate_lead:
                lead = candidate_lead[:145]
                excerpt = ""
        except Exception:
            pass

    body = f"{lead}\n\n{excerpt}\n\n" if excerpt else f"{lead}\n\n"
    suffix = f"{utm_url}\n{tag_str}"
    max_body = 298 - len(suffix)
    if len(body) > max_body:
        body = body[: max(0, max_body - 3)].rstrip() + "...\n\n"
    return f"{body}{suffix}"[:300]


def post_bluesky_batch(target_posts: int | None = None) -> int:
    if target_posts is None:
        target_posts = int(os.environ.get("BLUESKY_POSTS_PER_RUN", "1"))

    handle = os.environ.get("BLUESKY_HANDLE", "").strip()
    app_password = os.environ.get("BLUESKY_APP_PASSWORD", "").strip()
    if not handle or not app_password:
        print("[post_bluesky] Missing BLUESKY_HANDLE or BLUESKY_APP_PASSWORD; skipping.")
        return 0

    posted: List[Dict[str, Any]] = load_json(BLUESKY_POSTED_JSON, [])
    seen_md5 = {p.get("md5") for p in posted}
    articles = requests.get(NEWS_FEED_JSON_URL, timeout=20).json().get("articles", [])

    bsky_strat = load_json(WINNING_STRATEGY_JSON, {}).get("bluesky", {})
    top_cats = bsky_strat.get("top_categories", [])
    ordered_articles = _prioritize_articles(articles, seen_md5, top_cats)

    session = _create_session(handle, app_password)
    jwt = session["accessJwt"]
    did = session["did"]
    gemini = GeminiClient()

    sent = 0
    for art in ordered_articles:
        if sent >= target_posts:
            break
        digest = hashlib.md5(art["url"].encode("utf-8")).hexdigest()
        if digest in seen_md5:
            continue

        cat = art.get("category", "pet")
        utm_url = f"{art['url']}?{urlencode({'utm_source': 'bluesky', 'utm_medium': 'social', 'utm_campaign': cat})}"
        text = _compose_post_text(art, utm_url, bsky_strat, gemini)

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        record: Dict[str, Any] = {
            "$type": "app.bsky.feed.post",
            "text": text,
            "createdAt": now_iso,
            "langs": ["en-US"],
        }

        start = text.find(utm_url)
        if start >= 0:
            b_start = len(text[:start].encode("utf-8"))
            b_end = b_start + len(utm_url.encode("utf-8"))
            record["facets"] = [
                {
                    "index": {"byteStart": b_start, "byteEnd": b_end},
                    "features": [{"$type": "app.bsky.richtext.facet#link", "uri": utm_url}],
                }
            ]

        resp = requests.post(
            f"{BSKY_API}/com.atproto.repo.createRecord",
            headers={"Authorization": f"Bearer {jwt}"},
            json={
                "repo": did,
                "collection": "app.bsky.feed.post",
                "record": record,
            },
            timeout=20,
        )
        if resp.ok:
            posted.append(
                {
                    "article_id": art["id"],
                    "category": cat,
                    "md5": digest,
                    "uri": resp.json().get("uri", ""),
                    "posted_at": now_iso,
                }
            )
            seen_md5.add(digest)
            sent += 1

    save_json(BLUESKY_POSTED_JSON, posted[-2000:])
    print(f"[post_bluesky] Posted {sent} updates.")
    return sent


if __name__ == "__main__":
    post_bluesky_batch()
