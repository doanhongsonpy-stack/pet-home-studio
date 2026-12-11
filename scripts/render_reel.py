"""Render 1080x1920 vertical Reels with dynamic 3-segment overlays, cover photo card, and Kokoro audio."""

from __future__ import annotations

import io
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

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


def _download_cover_card(cover_image_url: str, width: int, height: int) -> Optional[Image.Image]:
    """Fetch article cover image and frame it as a crisp rounded card."""
    if not cover_image_url:
        return None
    try:
        resp = requests.get(cover_image_url, timeout=20)
        resp.raise_for_status()
        src = Image.open(io.BytesIO(resp.content)).convert("RGBA")
        fitted = ImageOps.fit(src, (width, height), method=Image.Resampling.LANCZOS)

        mask = Image.new("L", (width, height), 0)
        mdraw = ImageDraw.Draw(mask)
        mdraw.rounded_rectangle([(0, 0), (width - 1, height - 1)], radius=24, fill=255)

        card = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        card.paste(fitted, (0, 0), mask)

        bdraw = ImageDraw.Draw(card)
        bdraw.rounded_rectangle(
            [(1, 1), (width - 2, height - 2)],
            radius=24,
            outline=(*CREAM, 215),
            width=3,
        )
        return card
    except Exception as exc:
        print(f"[render_reel] Cover card skipped: {exc}")
        return None


def _draw_point_badge(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    size: int,
    idx: int,
    is_checklist: bool,
    is_active: bool,
    num_font: ImageFont.FreeTypeFont,
) -> None:
    fill_color = (*TERRACOTTA, 255) if is_active else (58, 76, 96, 225)
    outline_color = (*CREAM, 230) if is_active else (*CREAM, 90)
    draw.ellipse([(x, y), (x + size, y + size)], fill=fill_color, outline=outline_color, width=2)
    if is_checklist:
        # Crisp vector checkmark inside circle
        p1 = (x + int(size * 0.24), y + int(size * 0.54))
        p2 = (x + int(size * 0.43), y + int(size * 0.72))
        p3 = (x + int(size * 0.76), y + int(size * 0.31))
        draw.line([p1, p2, p3], fill=(*CREAM, 255), width=4)
    else:
        label = str(idx + 1)
        nb = draw.textbbox((0, 0), label, font=num_font)
        nw, nh = nb[2] - nb[0], nb[3] - nb[1]
        draw.text(
            (x + (size - nw) // 2, y + (size - nh) // 2 - 2),
            label,
            fill=(*CREAM, 255),
            font=num_font,
        )


def _create_overlay_png(
    hook_text: str,
    caption_points: List[str],
    channel_name: str,
    layout: str,
    out_png: Path,
    segment_idx: int = 0,
    total_segments: int = 3,
    cover_image_url: str = "",
) -> Path:
    """Build transparent 1080x1920 PNG overlay inside Facebook Reels safe zones."""
    chosen = layout if layout in LAYOUT_STYLES else "split_headline"
    img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Safe zone: x=68..910 (avoids right-side FB Reels icons); y=150..1620 (avoids bottom UI)
    card_left = 68
    card_right = 910
    inner_left = card_left + 34
    text_max_w = (card_right - 34) - inner_left  # 774px

    layout_themes: Dict[str, Tuple[Tuple[int, int, int, int], Tuple[int, int, int, int]]] = {
        "split_headline": ((*NAVY, 232), (*TERRACOTTA, 255)),
        "alert_banner": ((164, 48, 36, 238), (*CREAM, 255)),
        "caption_card": ((24, 34, 48, 232), (*TERRACOTTA, 255)),
        "checklist_overlay": ((28, 72, 60, 234), (*TERRACOTTA, 255)),
    }
    top_bg, accent_bar = layout_themes[chosen]

    badge_font = _load_font("sans", 28)
    headline_font = _load_font("serif", 68)
    headline_lines = _wrap_text_px(draw, hook_text, headline_font, text_max_w, max_lines=3)
    if len(headline_lines) > 2:
        headline_font = _load_font("serif", 60)
        headline_lines = _wrap_text_px(draw, hook_text, headline_font, text_max_w, max_lines=3)

    hl_step = _measure_line_height(draw, headline_font, spacing=12)
    top_y = 148
    badge_h = 44
    top_pad = 26
    hl_block_h = max(len(headline_lines), 1) * hl_step
    top_card_bottom = min(top_y + top_pad + badge_h + 18 + hl_block_h + 22, 560)

    draw.rounded_rectangle(
        [(card_left, top_y), (card_right, top_card_bottom)],
        radius=28,
        fill=top_bg,
        outline=(*CREAM, 95),
        width=2,
    )
    draw.rounded_rectangle(
        [(card_left + 12, top_y + 22), (card_left + 22, top_card_bottom - 22)],
        radius=5,
        fill=accent_bar,
    )

    badge_txt = (channel_name or "COZY HOME DISPATCH").upper()
    badge_bbox = draw.textbbox((0, 0), badge_txt, font=badge_font)
    pill_w = min((badge_bbox[2] - badge_bbox[0]) + 34, text_max_w)
    draw.rounded_rectangle(
        [(inner_left, top_y + top_pad), (inner_left + pill_w, top_y + top_pad + badge_h)],
        radius=12,
        fill=(*TERRACOTTA, 255) if chosen != "alert_banner" else (*NAVY, 255),
    )
    draw.text((inner_left + 17, top_y + top_pad + 8), badge_txt, fill=(*CREAM, 255), font=badge_font)

    hy = top_y + top_pad + badge_h + 18
    for line in headline_lines:
        draw.text((inner_left, hy), line, fill=(*CREAM, 255), font=headline_font)
        hy += hl_step

    # Bottom takeaway card (y <= 1620)
    badge_size = 38
    pt_text_x = inner_left + badge_size + 16
    pt_text_max_w = (card_right - 34) - pt_text_x
    cap_font = _load_font("sans", 40)
    cap_step = _measure_line_height(draw, cap_font, spacing=8)
    num_font = _load_font("sans", 22)
    cta_font = _load_font("sans", 30)

    clean_pts = [str(pt).replace("[CHECK]", "").strip() for pt in (caption_points or [])[:3] if str(pt).strip()]
    rendered_points: List[List[str]] = []
    for pt in clean_pts:
        pts_lines = _wrap_text_px(draw, pt, cap_font, pt_text_max_w, max_lines=2)
        if pts_lines:
            rendered_points.append(pts_lines)

    row_gap = 18
    pts_block_h = sum(max(len(pl) * cap_step, badge_size) for pl in rendered_points) + max(len(rendered_points) - 1, 0) * row_gap
    bottom_limit = 1620
    cta_block_h = 64
    bottom_card_top = max(1060, bottom_limit - (28 + pts_block_h + 18 + cta_block_h + 22))

    # Segment 0: insert sharp article cover photo cleanly between top & bottom cards
    if segment_idx == 0 and cover_image_url:
        avail_h = (bottom_card_top - 22) - (top_card_bottom + 22)
        if avail_h >= 260:
            card_w = card_right - card_left
            card_h = min(468, avail_h)
            cover_card = _download_cover_card(cover_image_url, card_w, card_h)
            if cover_card is not None:
                paste_y = top_card_bottom + 22 + (avail_h - card_h) // 2
                img.paste(cover_card, (card_left, paste_y), cover_card)

    draw.rounded_rectangle(
        [(card_left, bottom_card_top), (card_right, bottom_limit)],
        radius=28,
        fill=(*NAVY, 232),
        outline=(*TERRACOTTA, 195),
        width=3,
    )

    cy = bottom_card_top + 26
    is_checklist = chosen == "checklist_overlay"
    for p_idx, pl in enumerate(rendered_points):
        is_active = p_idx == (segment_idx % max(len(rendered_points), 1))
        row_h = max(len(pl) * cap_step, badge_size)
        if is_active:
            draw.rounded_rectangle(
                [(card_left + 18, cy - 8), (card_right - 18, cy + row_h + 4)],
                radius=16,
                fill=(*TERRACOTTA, 48),
                outline=(*TERRACOTTA, 145),
                width=2,
            )
        _draw_point_badge(draw, inner_left, cy + 4, badge_size, p_idx, is_checklist, is_active, num_font)
        txt_fill = (255, 255, 255, 255) if is_active else (232, 224, 214, 210)
        ly = cy
        for line in pl:
            draw.text((pt_text_x, ly), line, fill=txt_fill, font=cap_font)
            ly += cap_step
        cy += row_h + row_gap

    cta_y = bottom_limit - 72
    draw.line([(inner_left, cta_y - 12), (card_right - 34, cta_y - 12)], fill=(*TERRACOTTA, 190), width=2)
    draw.text(
        (inner_left, cta_y),
        "Full guide + link in first comment",
        fill=(255, 204, 153, 255),
        font=cta_font,
    )

    # Progress bar along bottom of takeaway card
    bar_y = bottom_limit - 22
    bar_w = (card_right - 34) - inner_left
    prog = min(1.0, (segment_idx + 1) / max(total_segments, 1))
    draw.rounded_rectangle([(inner_left, bar_y), (inner_left + bar_w, bar_y + 8)], radius=4, fill=(55, 68, 84, 210))
    draw.rounded_rectangle(
        [(inner_left, bar_y), (inner_left + max(24, int(bar_w * prog)), bar_y + 8)],
        radius=4,
        fill=(*TERRACOTTA, 255),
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
    cover_image_url: str = "",
) -> Path:
    """Stitch 3 B-roll clips to 1080x1920 with 3 dynamic overlays, cover card, and Kokoro audio."""
    if len(broll_clips) < 1:
        raise ValueError("At least 1 B-roll clip is required (3 recommended).")

    work_dir = TMP_DIR / "renders" / job_id
    work_dir.mkdir(parents=True, exist_ok=True)

    clips_to_use = (broll_clips * 3)[:3]
    per_clip_dur = max(round(audio_duration / 3.0, 2), 2.5)
    seg_paths: List[Path] = []

    for idx, clip in enumerate(clips_to_use):
        overlay_png = _create_overlay_png(
            hook_text=hook_text,
            caption_points=caption_points,
            channel_name=channel_name,
            layout=layout,
            out_png=work_dir / f"overlay_{idx}.png",
            segment_idx=idx,
            total_segments=len(clips_to_use),
            cover_image_url=cover_image_url if idx == 0 else "",
        )
        seg_out = work_dir / f"seg_{idx}.mp4"
        cmd_seg = [
            "ffmpeg", "-y",
            "-stream_loop", "-1",
            "-i", str(clip),
            "-i", str(overlay_png),
            "-t", str(per_clip_dur),
            "-filter_complex",
            "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,eq=brightness=-0.05:contrast=1.04,fps=30[bg];[bg][1:v]overlay=0:0[v]",
            "-map", "[v]",
            "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
            str(seg_out),
        ]
        subprocess.run(cmd_seg, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        seg_paths.append(seg_out)

    concat_txt = work_dir / "concat.txt"
    concat_txt.write_text(
        "\n".join([f"file '{p.resolve().as_posix()}'" for p in seg_paths]),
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
            "-i", str(audio_wav),
            "-map", "0:v",
            "-map", "1:a",
            "-shortest",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "128k",
            str(final_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return final_mp4
