"""4x/day Reels automation pipeline across 5 Kokoro-ONNX Facebook Fanpages."""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from typing import Any, Dict, List

import requests

from composio_fb import (
    ComposioFacebookClient,
    build_utm_article_url,
    format_composite_post_id,
)
from config import (
    CHANNELS_JSON,
    NEWS_FEED_JSON_URL,
    POSTED_HISTORY_JSON,
    TMP_DIR,
    WINNING_STRATEGY_JSON,
    load_json,
    save_json,
)
from fetch_broll import download_broll_clips
from gemini_client import GeminiClient
from render_reel import LAYOUT_STYLES, render_reel_mp4
from tts_kokoro import synthesize_voiceover


def _fetch_latest_news() -> List[Dict[str, Any]]:
    resp = requests.get(NEWS_FEED_JSON_URL, timeout=20)
    resp.raise_for_status()
    return resp.json().get("articles", [])


def run_reels_pipeline(max_channels_per_run: int = 2) -> int:
    channels_cfg = load_json(CHANNELS_JSON, {}).get("channels", [])
    strategy = load_json(WINNING_STRATEGY_JSON, {}).get("channels", {})
    history: List[Dict[str, Any]] = load_json(POSTED_HISTORY_JSON, [])
    posted_keys = {(h.get("channel"), h.get("article_id")) for h in history}

    gemini = GeminiClient()
    fb = ComposioFacebookClient()
    if not gemini.has_keys():
        print("[auto_pipeline] Missing Gemini API keys; aborting.")
        return 0

    articles = _fetch_latest_news()
    if not articles:
        print("[auto_pipeline] No articles available from news.json.")
        return 0

    reel_channels = [c for c in channels_cfg if c.get("enabled") and c.get("mode") == "reel"]
    posted_count = 0

    for idx, ch in enumerate(reel_channels):
        if posted_count >= max_channels_per_run:
            break

        code = ch["code"]
        page_id = os.environ.get(ch.get("page_id_env", ""), "").strip()
        allowed_cats = set(ch.get("categories", ["pet", "home"]))
        candidate = next(
            (
                a
                for a in articles
                if a.get("category") in allowed_cats and (code, a.get("id")) not in posted_keys
            ),
            None,
        )
        if not candidate:
            continue

        ch_strat = strategy.get(code, {})
        preferred_layout = ch_strat.get("preferred_layout") or LAYOUT_STYLES[idx % len(LAYOUT_STYLES)]
        hook_style = ch_strat.get("hook_style", "question")

        prompt = f"""Create a 35-second U.S. Facebook Reel script for page "{ch['name']}" ({ch['niche']}).
Hook style: {hook_style}
Article Title: {candidate['title']}
Article Summary: {candidate.get('excerpt', '')}

Return strictly JSON:
{{
  "hook_text": "Punchy 6-10 word on-screen headline",
  "voiceover_script": "Natural spoken U.S. English narration (75-95 words), no hashtags, no URLs",
  "caption_points": ["Short takeaway 1", "Short takeaway 2", "Short takeaway 3"],
  "broll_query": "3-word stock video search query",
  "post_caption": "Engaging Facebook Reel caption (140-220 chars) + 3 relevant hashtags"
}}"""

        try:
            script_data = gemini.generate_json(prompt, max_output_tokens=1280, temperature=0.5)
            job_id = f"{code}-{hashlib.md5(candidate['id'].encode()).hexdigest()[:6]}"

            wav_path, dur = synthesize_voiceover(
                script_data["voiceover_script"],
                ch.get("voice", "af_heart"),
                TMP_DIR / "audio" / f"{job_id}.wav",
            )
            clips = download_broll_clips(script_data.get("broll_query", "pet home"), job_id, 3)
            if not clips:
                print(f"[auto_pipeline] No B-roll clips found for {job_id}; skipping.")
                continue

            reel_mp4 = render_reel_mp4(
                job_id=job_id,
                broll_clips=clips,
                audio_wav=wav_path,
                audio_duration=dur,
                hook_text=script_data["hook_text"],
                caption_points=script_data.get("caption_points", []),
                channel_name=ch["name"],
                layout=preferred_layout,
            )

            post_id = ""
            if fb.is_configured() and page_id:
                upload_res = fb.upload_reel(page_id, str(reel_mp4), script_data["post_caption"])
                post_id = str(upload_res.get("data", {}).get("id") or upload_res.get("id") or "")
                if post_id:
                    utm_url = build_utm_article_url(
                        candidate["url"], ch["utm_source"], f"reel_{job_id}"
                    )
                    fb.post_first_comment_utm(
                        page_id=page_id,
                        post_id=post_id,
                        message=f"Read the full checklist & safety guide here: {utm_url}",
                    )

            history.append(
                {
                    "channel": code,
                    "mode": "reel",
                    "article_id": candidate["id"],
                    "layout": preferred_layout,
                    "composite_post_id": format_composite_post_id(page_id, post_id) if post_id else "",
                    "posted_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            )
            posted_keys.add((code, candidate["id"]))
            posted_count += 1
        except Exception as exc:
            print(f"[auto_pipeline] Channel {code} failed: {exc}")

    save_json(POSTED_HISTORY_JSON, history[-2000:])
    print(f"[auto_pipeline] Completed run. Reels processed: {posted_count}")
    return posted_count


if __name__ == "__main__":
    run_reels_pipeline()
