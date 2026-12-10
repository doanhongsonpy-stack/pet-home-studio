"""Fetch 3 royalty-free B-roll clips from Pexels/Pixabay Video APIs for vertical Reels."""

from __future__ import annotations

import os
from pathlib import Path
from typing import List

import requests

from config import TMP_DIR


def _search_pexels_videos(query: str, count: int = 3) -> List[str]:
    api_key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not api_key:
        return []
    try:
        resp = requests.get(
            "https://api.pexels.com/videos/search",
            params={"query": query, "orientation": "portrait", "per_page": count * 2},
            headers={"Authorization": api_key},
            timeout=20,
        )
        resp.raise_for_status()
        urls: List[str] = []
        for vid in resp.json().get("videos", []):
            files = sorted(
                vid.get("video_files", []),
                key=lambda f: abs((f.get("height") or 0) - 1280),
            )
            mp4 = next((f.get("link") for f in files if f.get("file_type") == "video/mp4"), None)
            if mp4:
                urls.append(mp4)
            if len(urls) >= count:
                break
        return urls
    except Exception:
        return []


def _search_pixabay_videos(query: str, count: int = 3) -> List[str]:
    api_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not api_key:
        return []
    try:
        resp = requests.get(
            "https://pixabay.com/api/videos/",
            params={"key": api_key, "q": query, "safesearch": "true", "per_page": count * 2},
            timeout=20,
        )
        resp.raise_for_status()
        urls: List[str] = []
        for hit in resp.json().get("hits", []):
            vids = hit.get("videos", {})
            mp4 = (vids.get("medium") or vids.get("small") or {}).get("url")
            if mp4:
                urls.append(mp4)
            if len(urls) >= count:
                break
        return urls
    except Exception:
        return []


def download_broll_clips(query: str, job_id: str, target_count: int = 3) -> List[Path]:
    """Download 3 B-roll clips into tmp/broll/<job_id>/."""
    out_dir = TMP_DIR / "broll" / job_id
    out_dir.mkdir(parents=True, exist_ok=True)

    urls = _search_pexels_videos(query, target_count)
    if len(urls) < target_count:
        urls.extend(_search_pixabay_videos(query, target_count - len(urls)))

    saved: List[Path] = []
    for idx, url in enumerate(urls[:target_count]):
        dest = out_dir / f"clip_{idx + 1}.mp4"
        try:
            r = requests.get(url, timeout=45, stream=True)
            r.raise_for_status()
            with dest.open("wb") as fh:
                for chunk in r.iter_content(chunk_size=65536):
                    if chunk:
                        fh.write(chunk)
            saved.append(dest)
        except Exception as exc:
            print(f"[fetch_broll] Failed clip {idx + 1}: {exc}")

    return saved
