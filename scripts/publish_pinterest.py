"""Daily Pinterest Publisher: 6-8 clean 1000x1500 Pin cards/day with ~480-char SEO descriptions."""

from __future__ import annotations

import base64
import io
import os
from datetime import datetime, timezone
from typing import Any, Dict, List
from urllib.parse import urlencode

import requests
from PIL import Image, ImageDraw, ImageFont

from config import (
    NEWS_FEED_JSON_URL,
    PINTEREST_POSTED_JSON,
    load_json,
    save_json,
)
from gemini_client import GeminiClient


def _build_pin_card_base64(image_url: str, title: str, category: str) -> str:
    """Create clean 1000x1500 vertical Pin card."""
    resp = requests.get(image_url, timeout=20)
    resp.raise_for_status()
    with Image.open(io.BytesIO(resp.content)) as photo:
        photo = photo.convert("RGB")
        # Crop center-square/tall top section 1000x980
        target_w, photo_h = 1000, 980
        scale = max(target_w / photo.width, photo_h / photo.height)
        resized = photo.resize(
            (int(photo.width * scale), int(photo.height * scale)),
            Image.Resampling.LANCZOS,
        )
        left = (resized.width - target_w) // 2
        top = (resized.height - photo_h) // 2
        hero = resized.crop((left, top, left + target_w, top + photo_h))

    canvas = Image.new("RGB", (1000, 1500), (250, 248, 245))
    canvas.paste(hero, (0, 0))

    draw = ImageDraw.Draw(canvas)
    badge_color = (44, 110, 92) if category == "pet" else (140, 90, 50)
    draw.rectangle([(0, 980), (1000, 1500)], fill=(250, 248, 245))
    draw.rectangle([(60, 1020), (340, 1068)], fill=badge_color)

    font = ImageFont.load_default()
    badge_txt = "PETS & VET CARE" if category == "pet" else "HOME & LIVING"
    draw.text((84, 1036), badge_txt, fill=(255, 255, 255), font=font)

    words = title.split()
    lines: List[str] = []
    cur = ""
    for w in words:
        t = (cur + " " + w).strip()
        if len(t) > 42:
            if cur:
                lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)

    y = 1110
    for ln in lines[:4]:
        draw.text((60, y), ln, fill=(30, 36, 33), font=font)
        y += 44

    draw.text((60, 1410), "COZYHOMEDISPATCH.COM", fill=(148, 70, 41), font=font)

    buf = io.BytesIO()
    canvas.save(buf, format="JPEG", quality=88, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def publish_daily_pins(target_pins: int = 7) -> int:
    token = os.environ.get("PINTEREST_ACCESS_TOKEN", "").strip()
    board_pet = os.environ.get("PINTEREST_BOARD_ID_PET", "").strip()
    board_home = os.environ.get("PINTEREST_BOARD_ID_HOME", "").strip()
    if not token or (not board_pet and not board_home):
        print("[publish_pinterest] Missing PINTEREST_ACCESS_TOKEN or board IDs; skipping.")
        return 0

    posted: List[Dict[str, Any]] = load_json(PINTEREST_POSTED_JSON, [])
    posted_ids = {p.get("article_id") for p in posted}
    articles = requests.get(NEWS_FEED_JSON_URL, timeout=20).json().get("articles", [])
    gemini = GeminiClient()

    created = 0
    for art in articles:
        if created >= target_pins:
            break
        if art.get("id") in posted_ids:
            continue

        cat = art.get("category", "pet")
        board_id = board_pet if cat == "pet" else (board_home or board_pet)
        if not board_id:
            continue

        seo_desc = f"{art['title']} — {art.get('excerpt', '')}"
        if gemini.has_keys():
            try:
                res = gemini.generate_json(
                    f"Write a Pinterest SEO description between 440 and 490 characters for U.S. readers.\n"
                    f"Title: {art['title']}\nSummary: {art.get('excerpt', '')}\n"
                    f"Include 4 relevant keywords naturally and end with a gentle save-for-later call to action.\n"
                    f'Return JSON: {{"description": "..."}}',
                    max_output_tokens=1024,
                    temperature=0.4,
                )
                seo_desc = res["description"].strip()[:495]
            except Exception:
                pass

        utm_link = f"{art['url']}?{urlencode({'utm_source': 'pinterest', 'utm_medium': 'pin', 'utm_campaign': cat})}"
        img_b64 = _build_pin_card_base64(art["image_url"], art["title"], cat)

        resp = requests.post(
            "https://api.pinterest.com/v5/pins",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json={
                "board_id": board_id,
                "title": art["title"][:100],
                "description": seo_desc,
                "link": utm_link,
                "media_source": {
                    "source_type": "image_base64",
                    "content_type": "image/jpeg",
                    "data": img_b64,
                },
            },
            timeout=30,
        )
        if resp.ok:
            posted.append(
                {
                    "article_id": art["id"],
                    "pin_id": resp.json().get("id", ""),
                    "category": cat,
                    "posted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            )
            posted_ids.add(art["id"])
            created += 1
        else:
            print(f"[publish_pinterest] API error {resp.status_code}: {resp.text[:200]}")

    save_json(PINTEREST_POSTED_JSON, posted[-2000:])
    print(f"[publish_pinterest] Created {created} Pins.")
    return created


if __name__ == "__main__":
    publish_daily_pins()
