"""Render 1080x1920 vertical Reels with 4 dynamic layouts, 3 B-roll clips, and Kokoro audio."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFont

from config import FONTS_DIR, TMP_DIR

LAYOUT_STYLES = (
    "split_headline",
    "alert_banner",
    "caption_card",
    "checklist_overlay",
)

# Brand palette: Navy #1E2A38, Terracotta #C85A32, Cream #FAF6F0
NAVY = (30, 42, 56)
TERRACOTTA = (200, 90, 50)
CREAM = (250, 246, 240)

FONT_CANDIDATES: Dict[str, List[str]] = {
    "serif": [
        str(FONTS_DIR / "Merriweather-Bold.ttf"),
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "C:/Windows/Fonts/georgiab.ttf",
        "C:/Windows/Fonts/timesbd.ttf",
    ],
    "sans": [
        str(FONTS_DIR / "Inter-Bold.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
    ],
}


def _load_font(style: str, size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES.get(style, FONT_CANDIDATES["sans"]):
        p = Path(path)
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size)
            except Exception:
                continue
    raise RuntimeError(f"No valid TrueType font found for style '{style}'. Check assets/fonts/.")


def _wrap_text_px(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    max_lines: int = 4,
) -> List[str]:
    words = (text or "").strip().split()
    if not words:
        return []
    lines: List[str] = []
    cur = ""
    for word in words:
        candidate = f"{cur} {word}".strip() if cur else word
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            cur = candidate
        else:
            if cur:
                lines.append(cur)
                if len(lines) >= max_lines:
                    return lines
            cur = word
    if cur and len(lines) < max_lines:
        lines.append(cur)
    return lines[:max_lines]


def _measure_line_height(draw: ImageDraw.ImageDraw, font: ImageFont.FreeTypeFont, spacing: int = 12) -> int:
    bbox = draw.textbbox((0, 0), "Ag", font=font)
    return (bbox[3] - bbox[1]) + spacing


def _create_overlay_png(
    hook_text: str,
    caption_points: List[str],
    channel_name: str,
    layout: str,
    out_png: Path,
) -> Path:
    """Build transparent 1080x1920 PNG overlay inside Facebook Reels safe zones."""
    chosen = layout if layout in LAYOUT_STYLES else "split_headline"
    img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Safe zone: x=68..910 (avoids right-side FB Reels icons); y=150..1620 (avoids bottom UI)
    card_left = 68
    card_right = 910
    inner_left = card_left + 36
    text_max_w = (card_right - 36) - inner_left  # 770px

    layout_themes: Dict[str, Tuple[Tuple[int, int, int, int], Tuple[int, int, int, int]]] = {
        "split_headline": ((*NAVY, 232), (*TERRACOTTA, 255)),
        "alert_banner": ((164, 48, 36, 238), (*CREAM, 255)),
        "caption_card": ((24, 34, 48, 232), (*TERRACOTTA, 255)),
        "checklist_overlay": ((28, 72, 60, 234), (*TERRACOTTA, 255)),
    }
    top_bg, accent_bar = layout_themes[chosen]

    badge_font = _load_font("sans", 30)
    headline_font = _load_font("serif", 72)
    headline_lines = _wrap_text_px(draw, hook_text, headline_font, text_max_w, max_lines=4)
    if len(headline_lines) > 3:
        headline_font = _load_font("serif", 64)
        headline_lines = _wrap_text_px(draw, hook_text, headline_font, text_max_w, max_lines=4)

    hl_step = _measure_line_height(draw, headline_font, spacing=14)
    top_y = 150
    badge_h = 46
    top_pad = 28
    hl_block_h = max(len(headline_lines), 1) * hl_step
    top_card_bottom = min(top_y + top_pad + badge_h + 18 + hl_block_h + 24, 590)

    draw.rounded_rectangle(
        [(card_left, top_y), (card_right, top_card_bottom)],
        radius=28,
        fill=top_bg,
        outline=(*CREAM, 90),
        width=2,
    )
    # Left brand accent stripe
    draw.rounded_rectangle(
        [(card_left + 12, top_y + 22), (card_left + 22, top_card_bottom - 22)],
        radius=5,
        fill=accent_bar,
    )

    # Channel badge pill
    badge_txt = (channel_name or "COZY HOME DISPATCH").upper()
    badge_bbox = draw.textbbox((0, 0), badge_txt, font=badge_font)
    pill_w = min((badge_bbox[2] - badge_bbox[0]) + 34, text_max_w)
    draw.rounded_rectangle(
        [(inner_left, top_y + top_pad), (inner_left + pill_w, top_y + top_pad + badge_h)],
        radius=12,
        fill=(*TERRACOTTA, 255) if chosen != "alert_banner" else (*NAVY, 255),
    )
    draw.text((inner_left + 17, top_y + top_pad + 8), badge_txt, fill=(*CREAM, 255), font=badge_font)

    # Headline text (64px-72px Merriweather Bold)
    hy = top_y + top_pad + badge_h + 20
    for line in headline_lines:
        draw.text((inner_left, hy), line, fill=(*CREAM, 255), font=headline_font)
        hy += hl_step

    # Bottom takeaway card (y <= 1620 to stay above FB Reels caption/controls)
    cap_font = _load_font("sans", 44)
    cap_step = _measure_line_height(draw, cap_font, spacing=10)
    cta_font = _load_font("sans", 32)

    rendered_points: List[List[str]] = []
    for pt in (caption_points or [])[:3]:
        prefix = "[CHECK] " if chosen == "checklist_overlay" else "• "
        pts_lines = _wrap_text_px(draw, f"{prefix}{pt}", cap_font, text_max_w, max_lines=2)
        if pts_lines:
            rendered_points.append(pts_lines)

    total_pt_lines = sum(len(pl) for pl in rendered_points)
    if total_pt_lines > 5:
        cap_font = _load_font("sans", 42)
        cap_step = _measure_line_height(draw, cap_font, spacing=8)
        rendered_points = []
        for pt in (caption_points or [])[:3]:
            prefix = "[CHECK] " if chosen == "checklist_overlay" else "• "
            pts_lines = _wrap_text_px(draw, f"{prefix}{pt}", cap_font, text_max_w, max_lines=2)
            if pts_lines:
                rendered_points.append(pts_lines)
        total_pt_lines = sum(len(pl) for pl in rendered_points)

    bottom_limit = 1620
    cta_block_h = 56
    pts_block_h = total_pt_lines * cap_step + max(len(rendered_points) - 1, 0) * 14
    bottom_card_top = max(1120, bottom_limit - (32 + pts_block_h + 20 + cta_block_h + 24))

    draw.rounded_rectangle(
        [(card_left, bottom_card_top), (card_right, bottom_limit)],
        radius=28,
        fill=(*NAVY, 232),
        outline=(*TERRACOTTA, 190),
        width=3,
    )

    cy = bottom_card_top + 30
    for pl in rendered_points:
        for line in pl:
            draw.text((inner_left, cy), line, fill=(*CREAM, 255), font=cap_font)
            cy += cap_step
        cy += 14

    cta_y = bottom_limit - 58
    draw.line([(inner_left, cta_y - 14), (card_right - 36, cta_y - 14)], fill=(*TERRACOTTA, 200), width=2)
    draw.text(
        (inner_left, cta_y),
        "Full guide + link in first comment",
        fill=(255, 204, 153, 255),
        font=cta_font,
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
