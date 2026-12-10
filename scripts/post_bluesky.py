"""Daily Bluesky Publisher: 4-6 posts/day via AT Protocol with MD5 deduplication."""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from typing import Any, Dict, List
from urllib.parse import urlencode

import requests

from config import BLUESKY_POSTED_JSON, NEWS_FEED_JSON_URL, load_json, save_json

BSKY_API = "https://bsky.social/xrpc"


def _create_session(handle: str, app_password: str) -> Dict[str, str]:
    resp = requests.post(
        f"{BSKY_API}/com.atproto.server.createSession",
        json={"identifier": handle, "password": app_password},
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()


def post_bluesky_batch(target_posts: int = 5) -> int:
    handle = os.environ.get("BLUESKY_HANDLE", "").strip()
    app_password = os.environ.get("BLUESKY_APP_PASSWORD", "").strip()
    if not handle or not app_password:
        print("[post_bluesky] Missing BLUESKY_HANDLE or BLUESKY_APP_PASSWORD; skipping.")
        return 0

    posted: List[Dict[str, Any]] = load_json(BLUESKY_POSTED_JSON, [])
    seen_md5 = {p.get("md5") for p in posted}
    articles = requests.get(NEWS_FEED_JSON_URL, timeout=20).json().get("articles", [])

    session = _create_session(handle, app_password)
    jwt = session["accessJwt"]
    did = session["did"]

    sent = 0
    for art in articles:
        if sent >= target_posts:
            break
        digest = hashlib.md5(art["url"].encode("utf-8")).hexdigest()
        if digest in seen_md5:
            continue

        cat = art.get("category", "pet")
        utm_url = f"{art['url']}?{urlencode({'utm_source': 'bluesky', 'utm_medium': 'social', 'utm_campaign': cat})}"
        tag = "#PetSafety #Dogs #Cats" if cat == "pet" else "#HomeTips #CleanHome"
        text = f"{art['title']}\n\n{art.get('excerpt', '')[:120]}\n\n{utm_url}\n{tag}"[:300]

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        record: Dict[str, Any] = {
            "$type": "app.bsky.feed.post",
            "text": text,
            "createdAt": now_iso,
            "langs": ["en-US"],
        }

        # Add clickable link facet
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
