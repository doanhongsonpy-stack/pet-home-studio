"""Render 1080x1920 vertical Reels with 4 dynamic layouts, 3 B-roll clips, and Kokoro audio."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import List

from PIL import Image, ImageDraw, ImageFont

from config import TMP_DIR

LAYOUT_STYLES = (
    "split_headline",
    "alert_banner",
    "caption_card",
    "checklist_overlay",
)


def _wrap_lines(text: str, max_chars: int = 26) -> List[str]:
    words = (text or "").split()
    lines: List[str] = []
    cur = ""
    for w in words:
        test = (cur + " " + w).strip()
        if len(test) > max_chars:
            if cur:
                lines.append(cur)
            cur = w
        else:
            cur = test
    if cur:
        lines.append(cur)
    return lines[:4]


def _create_overlay_png(
    hook_text: str,
    caption_points: List[str],
    channel_name: str,
    layout: str,
    out_png: Path,
) -> Path:
    """Build transparent 1080x1920 PNG overlay tailored to one of 4 dynamic layouts."""
    chosen = layout if layout in LAYOUT_STYLES else "split_headline"
    img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()

    banner_colors = {
        "split_headline": (24, 34, 30, 220),
        "alert_banner": (168, 52, 42, 232),
        "caption_card": (32, 42, 62, 220),
        "checklist_overlay": (34, 88, 72, 225),
    }
    box_color = banner_colors[chosen]

    # Top headline / hook bar
    draw.rounded_rectangle([(60, 140), (1020, 440)], radius=28, fill=box_color)
    draw.text((100, 175), channel_name.upper(), fill=(255, 214, 153, 255), font=font)

    y = 225
    for line in _wrap_lines(hook_text, 34):
        draw.text((100, y), line, fill=(255, 255, 255, 255), font=font)
        y += 42

    # Bottom takeaway / checklist card
    draw.rounded_rectangle([(60, 1360), (1020, 1710)], radius=26, fill=(18, 22, 20, 215))
    cy = 1400
    for pt in (caption_points or [])[:3]:
        prefix = "[CHECK] " if chosen == "checklist_overlay" else "> "
        draw.text((96, cy), (prefix + pt)[:58], fill=(242, 246, 244, 255), font=font)
        cy += 64

    draw.text(
        (96, 1650),
        "Full guide + link in first comment",
        fill=(255, 196, 140, 255),
        font=font,
    )
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, format="PNG")
    return out_png


def render_reel_mp4(
    job_id: str,
    broll_clips: List[Path],
    audio_wav: Path,
    audio_duration: float,
    hook_text: str,
    caption_points: List[str],
    channel_name: str,
    layout: str,
) -> Path:
    """Stitch 3 B-roll clips to 1080x1920, apply PNG overlay, and mux Kokoro audio."""
    if len(broll_clips) < 1:
        raise ValueError("At least 1 B-roll clip is required (3 recommended).")

    work_dir = TMP_DIR / "renders" / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    overlay_png = _create_overlay_png(
        hook_text, caption_points, channel_name, layout, work_dir / "overlay.png"
    )

    clips_to_use = (broll_clips * 3)[:3]
    per_clip_dur = max(round(audio_duration / 3.0, 2), 2.5)
    norm_paths: List[Path] = []

    for idx, clip in enumerate(clips_to_use):
        norm_out = work_dir / f"norm_{idx}.mp4"
        cmd_norm = [
            "ffmpeg", "-y",
            "-stream_loop", "-1",
            "-i", str(clip),
            "-t", str(per_clip_dur),
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30",
            "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            str(norm_out),
        ]
        subprocess.run(cmd_norm, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        norm_paths.append(norm_out)

    concat_txt = work_dir / "concat.txt"
    concat_txt.write_text(
        "\n".join([f"file '{p.resolve().as_posix()}'" for p in norm_paths]),
        encoding="utf-8",
    )
    stitched_mp4 = work_dir / "stitched.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(stitched_mp4)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    final_mp4 = work_dir / f"{job_id}_reel.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(stitched_mp4),
            "-i", str(overlay_png),
            "-i", str(audio_wav),
            "-filter_complex", "[0:v][1:v]overlay=0:0[v]",
            "-map", "[v]",
            "-map", "2:a",
            "-shortest",
            "-c:v", "libx264", "-preset", "medium", "-crf", "23", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            str(final_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return final_mp4
