"""Material 3 Expressive 320x320 circular LCD renderers for NZXT Kraken Z."""

from __future__ import annotations

import math
import time
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw

from m3_theme import (
    DEFAULT_THEME_KEY,
    blend_hex,
    get_pil_font,
    get_theme,
    hex_to_rgb,
    hex_to_rgba,
    pct_color,
    pct_color_expressive,
)

SCREEN = 320
SS = 2
W_SS = SCREEN * SS  # 640
CENTER = W_SS / 2.0


def chord_half_width(y_px: float, safe_r: float = 148.0) -> float:
    """Safe horizontal half-width (in logical 320px coords) at vertical coordinate y_px."""
    dy = float(y_px) - (SCREEN / 2.0)
    r2 = float(safe_r) ** 2 - dy * dy
    if r2 <= 0:
        return 0.0
    return math.sqrt(r2)


def _downscale(img: Image.Image) -> Image.Image:
    if img.mode != "RGB":
        img = img.convert("RGB")
    return img.resize((SCREEN, SCREEN), Image.LANCZOS)


def _split_label(label: str) -> Tuple[str, str]:
    if " · " in label:
        parts = label.split(" · ", 1)
        return parts[0].strip(), parts[1].strip()
    return label.strip(), ""


def _short_title(label: str) -> str:
    """Short unambiguous metric label for tight cards (distinguishes GPU load/temp/clock)."""
    title, sub = _split_label(label)
    low_sub = sub.lower()
    if title.upper() == "GPU":
        if "темп" in low_sub or "temp" in low_sub:
            return "GPU t°"
        if "част" in low_sub or "clock" in low_sub:
            return "GPU МГц"
    return title


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: float,
    start_size: int,
    min_size: int = 12,
    weight: str = "Black",
    condensed: bool = False,
):
    sz = int(start_size)
    while sz >= min_size:
        f = get_pil_font(sz, weight=weight, condensed=condensed)
        bbox = draw.textbbox((0, 0), text, font=f)
        tw = bbox[2] - bbox[0]
        if tw <= max_width:
            return f
        sz -= 2
    return get_pil_font(min_size, weight=weight, condensed=True)


def _draw_arc_round_caps(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r_outer: float,
    width: float,
    start_deg: float,
    sweep_deg: float,
    fill,
    draw_caps: bool = True,
) -> None:
    """Draw a thick circular arc with smooth rounded endcaps (PIL coords, 0=3 o'clock, CW)."""
    if sweep_deg <= 0.4:
        return
    sweep = min(359.8, float(sweep_deg))
    end_deg = start_deg + sweep
    bbox = [cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer]
    # Use polygon-like smoothness via PIL arc at 2x supersampling
    w_int = max(1, int(round(width)))
    draw.arc(bbox, start=start_deg, end=end_deg, fill=fill, width=w_int)

    if draw_caps:
        r_mid = r_outer - w_int / 2.0
        cap_r = w_int / 2.0 - 0.35
        for ang in (start_deg, end_deg):
            rad = math.radians(ang)
            px = cx + r_mid * math.cos(rad)
            py = cy + r_mid * math.sin(rad)
            draw.ellipse([px - cap_r, py - cap_r, px + cap_r, py + cap_r], fill=fill)


def _draw_expressive_bar(
    draw: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    pct: float,
    fill_color: str,
    track_color: str,
    stop_dot_color: Optional[str] = None,
) -> None:
    """Material 3 Expressive thick pill progress bar with subtle end stop-dot."""
    pct_c = max(0.0, min(100.0, float(pct)))
    h = y1 - y0
    r = h / 2.0
    total_w = x1 - x0
    if total_w <= h:
        draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=hex_to_rgba(track_color))
        return

    # Subtle M3 gap between active bar and remaining track when partially filled
    gap = 4.0 * SS if 2.0 < pct_c < 97.5 else 0.0
    active_w = total_w * (pct_c / 100.0)
    if pct_c > 0.5:
        active_w = max(h, min(total_w, active_w))

    # Draw remaining track
    if pct_c <= 0.5:
        draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=hex_to_rgba(track_color))
    elif pct_c >= 99.0:
        draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=hex_to_rgba(fill_color))
    else:
        tr_x0 = x0 + active_w + gap
        if tr_x0 + h < x1:
            draw.rounded_rectangle([tr_x0, y0, x1, y1], radius=r, fill=hex_to_rgba(track_color))
        else:
            # Track too short for gap; draw full track behind active bar
            draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=hex_to_rgba(track_color))
        draw.rounded_rectangle(
            [x0, y0, x0 + active_w, y1],
            radius=r,
            fill=hex_to_rgba(fill_color),
        )

    # M3 Expressive end stop-dot inside the right end of track
    if pct_c < 95.0:
        dot_col = stop_dot_color or fill_color
        dot_r = max(2.2 * SS, h * 0.22)
        dot_cx = x1 - r
        dot_cy = (y0 + y1) / 2.0
        draw.ellipse(
            [dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r],
            fill=hex_to_rgba(dot_col, 220),
        )


def _draw_pill_badge(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    text: str,
    font,
    bg_color: str,
    fg_color: str,
    pad_x: float = 11.0,
    pad_y: float = 4.0,
    bg_alpha: int = 255,
    outline_color: Optional[str] = None,
) -> Tuple[float, float, float, float]:
    """Draw a centered rounded pill badge and return its bounding box."""
    bb = draw.textbbox((0, 0), text, font=font)
    tw = bb[2] - bb[0]
    th = bb[3] - bb[1]
    bw = tw + pad_x * 2 * SS
    bh = max(th + pad_y * 2 * SS, 16 * SS)
    x0 = cx - bw / 2.0
    y0 = cy - bh / 2.0
    x1 = cx + bw / 2.0
    y1 = cy + bh / 2.0
    draw.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=bh / 2.0,
        fill=hex_to_rgba(bg_color, bg_alpha),
        outline=hex_to_rgba(outline_color, 180) if outline_color else None,
        width=SS if outline_color else 0,
    )
    draw.text((cx, cy), text, font=font, fill=hex_to_rgba(fg_color), anchor="mm")
    return (x0, y0, x1, y1)


def _draw_lcd_backdrop(
    theme: Dict[str, str],
    glow_color: Optional[str] = None,
    glow_strength: float = 0.22,
) -> Image.Image:
    """Create 640x640 RGBA backdrop with subtle radial tonal depth and bezel ring."""
    bg_hex = theme["lcd_bg"]
    img = Image.new("RGBA", (W_SS, W_SS), hex_to_rgba(bg_hex, 255))
    overlay = Image.new("RGBA", (W_SS, W_SS), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)

    # Soft concentric radial ambient glow
    accent = glow_color or theme["primary_container"]
    ar, ag, ab = hex_to_rgb(accent)
    steps = 14
    max_r = 156 * SS
    for i in range(steps, 0, -1):
        frac = i / steps
        r = max_r * frac
        alpha = int(255 * glow_strength * ((1.0 - frac) ** 1.7))
        if alpha > 0:
            od.ellipse([CENTER - r, CENTER - r, CENTER + r, CENTER + r], fill=(ar, ag, ab, alpha))

    img = Image.alpha_composite(img, overlay)
    d = ImageDraw.Draw(img)

    # Outer concentric bezel ring (crisp hairline at r=156)
    r_bez = 156 * SS
    d.ellipse(
        [CENTER - r_bez, CENTER - r_bez, CENTER + r_bez, CENTER + r_bez],
        outline=hex_to_rgba(theme["surface_container_high"], 220),
        width=int(1.8 * SS),
    )
    return img


def _metric_colors(pct: float, theme: Dict[str, str], lcd_style: str) -> Tuple[str, str, str]:
    """Return (accent_fill, badge_bg, badge_fg) based on pct and style."""
    if lcd_style == "minimal":
        col = pct_color(pct, theme)
    else:
        col = pct_color_expressive(pct, theme) if pct >= 68 else pct_color(pct, theme) if pct > 85 else theme["primary"]
        if pct >= 68:
            col = pct_color(pct, theme)
    badge_bg = blend_hex(theme["surface_container_high"], col, 0.24)
    return col, badge_bg, col


# ---------------------------------------------------------------------------
# Public LCD Renderers
# ---------------------------------------------------------------------------

def render_metrics_lcd(
    blocks: Sequence[Tuple[str, str, float]],
    theme: Optional[Dict[str, str]] = None,
    lcd_style: str = "expressive",
) -> Image.Image:
    """Render 1..4+ metrics cleanly inside the circular 320x320 Kraken Z display."""
    th = theme or get_theme(DEFAULT_THEME_KEY)
    style = lcd_style if lcd_style in ("expressive", "minimal") else "expressive"

    if not blocks:
        return render_clock_lcd(th, style)

    n = len(blocks)
    lead_pct = float(blocks[0][2])
    lead_col = pct_color_expressive(lead_pct, th)
    img = _draw_lcd_backdrop(
        th,
        glow_color=lead_col if style == "expressive" else th["surface_container_high"],
        glow_strength=0.22 if style == "expressive" else 0.12,
    )
    d = ImageDraw.Draw(img)

    if n == 1:
        _render_single_metric(d, blocks[0], th, style)
    elif n == 2:
        _render_dual_metrics(d, blocks[:2], th, style, base_img=img)
    elif n == 3:
        _render_triple_metrics(d, blocks[:3], th, style)
    else:
        _render_quad_metrics(d, blocks[:4], max(0, n - 4), th, style)

    return _downscale(img)


def _split_value_unit(text: str) -> Tuple[str, str]:
    """Split a formatted metric string into (hero_number, unit_or_capacity)."""
    s = (text or "").strip()
    if not s:
        return "—", ""
    # e.g. "15.4 / 32 GB" -> ("15.4", "/ 32 GB")
    if " / " in s:
        left, right = s.split(" / ", 1)
        return left.strip(), f"/ {right.strip()}"
    # e.g. "2420 об/хв", "36.4 °C", "74 %", "2640 МГц"
    parts = s.split(" ", 1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return s, ""


def _compact_unit(unit: str) -> str:
    """Shorten secondary capacity/unit strings for small circular complication pods."""
    u = (unit or "").strip()
    if u.startswith("/ "):
        return "/" + u[2:]
    return u


def _draw_gauge_arc(
    d: ImageDraw.ImageDraw,
    r_outer: float,
    width: float,
    start_deg: float,
    sweep_deg: float,
    pct: float,
    accent_color: str,
    track_color: str,
    direction: int = 1,
    stop_dot: bool = True,
) -> None:
    """Draw a concentric M3 Expressive perimeter arc (dir=+1 CW, dir=-1 CCW) with rounded caps."""
    pct_c = max(0.0, min(100.0, float(pct)))
    active = sweep_deg * (pct_c / 100.0)
    track_start = start_deg if direction >= 0 else (start_deg - sweep_deg)

    _draw_arc_round_caps(
        d, CENTER, CENTER, r_outer, width, track_start, sweep_deg,
        fill=hex_to_rgba(track_color, 255),
    )
    if active > 0.6:
        act_start = start_deg if direction >= 0 else (start_deg - active)
        _draw_arc_round_caps(
            d, CENTER, CENTER, r_outer, width, act_start, active,
            fill=hex_to_rgba(accent_color, 255),
        )
    if stop_dot and pct_c < 95.0:
        end_deg = (start_deg + sweep_deg) if direction >= 0 else (start_deg - sweep_deg)
        rad = math.radians(end_deg)
        rm = r_outer - width / 2.0
        dx, dy = CENTER + rm * math.cos(rad), CENTER + rm * math.sin(rad)
        dr = max(2.0 * SS, width * 0.22)
        d.ellipse([dx - dr, dy - dr, dx + dr, dy + dr], fill=hex_to_rgba(accent_color, 225))


def _render_single_metric(
    d: ImageDraw.ImageDraw,
    block: Tuple[str, str, float],
    th: Dict[str, str],
    style: str,
) -> None:
    """Full-circle Wear OS / Material 3 Expressive hero dial with 270° perimeter arc."""
    label, text, pct = block
    pct_c = max(0.0, min(100.0, float(pct)))
    title, subtitle = _split_label(label)
    hero, unit = _split_value_unit(text)
    accent = pct_color(pct_c, th) if pct_c >= 65 else th["primary"]
    if style == "minimal":
        accent = pct_color(pct_c, th)

    r_gauge = 150 * SS
    w_gauge = (17 if style == "expressive" else 10) * SS
    _draw_gauge_arc(
        d, r_gauge, w_gauge, 135.0, 270.0, pct_c,
        accent_color=accent, track_color=th["surface_container_high"],
        direction=1, stop_dot=True,
    )

    # Inner concentric tonal circle
    r_inner = 121 * SS
    if style == "expressive":
        d.ellipse(
            [CENTER - r_inner, CENTER - r_inner, CENTER + r_inner, CENTER + r_inner],
            fill=hex_to_rgba(th["surface_container"], 225),
            outline=hex_to_rgba(th["outline_variant"], 145),
            width=SS,
        )
    else:
        d.ellipse(
            [CENTER - r_inner, CENTER - r_inner, CENTER + r_inner, CENTER + r_inner],
            outline=hex_to_rgba(th["outline_variant"], 110),
            width=SS,
        )

    # Top tonal pill badge
    f_title = get_pil_font(14 * SS, weight="Bold")
    _draw_pill_badge(
        d, CENTER, 84 * SS, title.upper(), f_title,
        bg_color=th["primary_container"] if style == "expressive" else th["surface_container_high"],
        fg_color=th["on_primary_container"] if style == "expressive" else th["on_surface"],
        pad_x=14, pad_y=4.5,
    )

    # Giant split hero number + unit/subtitle below
    f_hero = _fit_font(d, hero, max_width=192 * SS, start_size=72 * SS, min_size=34 * SS, weight="Black")
    d.text((CENTER, 152 * SS), hero, font=f_hero, fill=hex_to_rgba(th["on_surface"]), anchor="mm")

    if unit and subtitle:
        sub_line = f"{unit} · {subtitle}" if len(unit) <= 4 else unit
    else:
        sub_line = unit or subtitle
    if sub_line:
        f_sub = _fit_font(d, sub_line, max_width=184 * SS, start_size=16 * SS, min_size=11 * SS, weight="SemiBold")
        d.text((CENTER, 204 * SS), sub_line, font=f_sub, fill=hex_to_rgba(th["on_surface_variant"]), anchor="mm")

    # Bottom percentage pill nestled in the 90° arc opening
    f_pct = get_pil_font(15 * SS, weight="Bold")
    pct_bg = blend_hex(th["surface_container_high"], accent, 0.28)
    _draw_pill_badge(
        d, CENTER, 260 * SS, f"{pct_c:.0f}%", f_pct,
        bg_color=pct_bg, fg_color=accent, pad_x=16, pad_y=5,
    )


def _draw_hemisphere_dome(
    base_img: Image.Image,
    is_top: bool,
    r_inner_px: float,
    gap_half_px: float,
    fill_hex: str,
    outline_hex: str,
) -> None:
    """Draw a smooth circular hemisphere dome clipped concentrically inside r_inner."""
    r = r_inner_px * SS
    gh = gap_half_px * SS
    y_edge = (CENTER - gh) if is_top else (CENTER + gh)
    layer = Image.new("RGBA", (W_SS, W_SS), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    # Full circle fill + crisp ring
    ld.ellipse(
        [CENTER - r, CENTER - r, CENTER + r, CENTER + r],
        fill=hex_to_rgba(fill_hex, 232),
        outline=hex_to_rgba(outline_hex, 155),
        width=SS,
    )
    # Flat equatorial inner mask with subtle rounded inner edge
    clip_mask = Image.new("L", (W_SS, W_SS), 0)
    cm = ImageDraw.Draw(clip_mask)
    if is_top:
        cm.rounded_rectangle([0, 0, W_SS, y_edge], radius=12 * SS, fill=255)
    else:
        cm.rounded_rectangle([0, y_edge, W_SS, W_SS], radius=12 * SS, fill=255)

    # Apply mask cleanly to layer alpha
    alpha = layer.split()[3]
    masked_alpha = Image.eval(alpha, lambda a: a)
    from PIL import ImageChops
    masked_alpha = ImageChops.multiply(masked_alpha, clip_mask)
    layer.putalpha(masked_alpha)
    base_img.alpha_composite(layer)


def _draw_split_value_centered(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    hero: str,
    unit: str,
    max_width: float,
    hero_px: int,
    unit_px: int,
    hero_col: str,
    unit_col: str,
) -> None:
    """Render bold hero numeral + smaller baseline-aligned unit centered as one balanced unit."""
    if not unit:
        f_h = _fit_font(d, hero, max_width=max_width, start_size=hero_px * SS, min_size=18 * SS, weight="Black")
        d.text((cx, cy), hero, font=f_h, fill=hex_to_rgba(hero_col), anchor="mm")
        return

    h_sz = hero_px * SS
    u_sz = unit_px * SS
    gap = 6 * SS
    while h_sz >= 20 * SS:
        fh = get_pil_font(h_sz, weight="Black")
        fu = get_pil_font(max(11 * SS, u_sz), weight="SemiBold")
        bh = d.textbbox((0, 0), hero, font=fh)
        bu = d.textbbox((0, 0), unit, font=fu)
        wh = bh[2] - bh[0]
        wu = bu[2] - bu[0]
        if wh + gap + wu <= max_width:
            x0 = cx - (wh + gap + wu) / 2.0
            # Baseline alignment: align bottoms of hero & unit visually
            hh = bh[3] - bh[1]
            d.text((x0 + wh / 2.0, cy), hero, font=fh, fill=hex_to_rgba(hero_col), anchor="mm")
            d.text((x0 + wh + gap, cy + hh * 0.14), unit, font=fu, fill=hex_to_rgba(unit_col), anchor="lm")
            return
        h_sz -= 2 * SS
        u_sz = max(11 * SS, int(u_sz * 0.94))

    f_fb = _fit_font(d, f"{hero} {unit}", max_width=max_width, start_size=24 * SS, min_size=14 * SS, weight="ExtraBold")
    d.text((cx, cy), f"{hero} {unit}", font=f_fb, fill=hex_to_rgba(hero_col), anchor="mm")


def _render_dual_metrics(
    d: ImageDraw.ImageDraw,
    blocks: Sequence[Tuple[str, str, float]],
    th: Dict[str, str],
    style: str,
    base_img: Optional[Image.Image] = None,
) -> None:
    """Dual-Hemisphere Split Circular Dial with twin 132° curved perimeter arcs."""
    r_arc = 150 * SS
    w_arc = (13 if style == "expressive" else 9) * SS

    p0 = max(0.0, min(100.0, float(blocks[0][2])))
    c0, bg0, fg0 = _metric_colors(p0, th, style)
    p1 = max(0.0, min(100.0, float(blocks[1][2])))
    c1, bg1, fg1 = _metric_colors(p1, th, style)

    # Top 132° arc (left -> right across top: 204° -> 336°)
    _draw_gauge_arc(d, r_arc, w_arc, 204.0, 132.0, p0, c0, th["surface_container_high"], direction=1, stop_dot=True)
    # Bottom 132° arc (left -> right across bottom: 156° -> 24°)
    _draw_gauge_arc(d, r_arc, w_arc, 156.0, 132.0, p1, c1, th["surface_container_high"], direction=-1, stop_dot=True)

    if style == "expressive" and base_img is not None:
        _draw_hemisphere_dome(base_img, True, 129.0, 5.0, th["surface_container"], th["outline_variant"])
        _draw_hemisphere_dome(base_img, False, 129.0, 5.0, th["surface_container"], th["outline_variant"])
        # Re-bind draw handle after alpha_composite
        d = ImageDraw.Draw(base_img)
    else:
        d.line(
            [(CENTER - 118 * SS, CENTER), (CENTER + 118 * SS, CENTER)],
            fill=hex_to_rgba(th["outline_variant"], 160),
            width=int(1.4 * SS),
        )
        dr = 3.2 * SS
        d.ellipse([CENTER - dr, CENTER - dr, CENTER + dr, CENTER + dr], fill=hex_to_rgba(th["primary"], 220))

    # Top hemisphere content (equatorial-centered for max width!)
    t0, _ = _split_label(blocks[0][0])
    h0, u0 = _split_value_unit(blocks[0][1])
    f_pill = get_pil_font(12 * SS, weight="Bold")
    _draw_pill_badge(
        d, CENTER, 70 * SS, f"{t0} · {p0:.0f}%", f_pill,
        bg_color=bg0, fg_color=fg0, pad_x=12, pad_y=3.5,
    )
    _draw_split_value_centered(
        d, CENTER, 118 * SS, h0, u0,
        max_width=232 * SS, hero_px=44, unit_px=18,
        hero_col=th["on_surface"], unit_col=th["on_surface_variant"],
    )

    # Bottom hemisphere content
    t1, _ = _split_label(blocks[1][0])
    h1, u1 = _split_value_unit(blocks[1][1])
    _draw_split_value_centered(
        d, CENTER, 202 * SS, h1, u1,
        max_width=232 * SS, hero_px=44, unit_px=18,
        hero_col=th["on_surface"], unit_col=th["on_surface_variant"],
    )
    _draw_pill_badge(
        d, CENTER, 250 * SS, f"{t1} · {p1:.0f}%", f_pill,
        bg_color=bg1, fg_color=fg1, pad_x=12, pad_y=3.5,
    )


def _draw_radial_pod_content(
    d: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    title: str,
    hero: str,
    unit: str,
    accent: str,
    th: Dict[str, str],
    max_w: float,
    hero_px: int,
    title_dy: float,
    val_dy: float,
    unit_dy: float,
    title_px: float = 12,
    unit_px: float = 11.5,
) -> None:
    f_lbl = get_pil_font(title_px * SS, weight="SemiBold", condensed=len(title) > 6)
    lbb = d.textbbox((0, 0), title, font=f_lbl)
    lw = lbb[2] - lbb[0]
    dot_r = 3.0 * SS
    gap = 5 * SS
    tot = dot_r * 2 + gap + lw
    sx = cx - tot / 2.0
    ty = cy + title_dy * SS
    d.ellipse([sx, ty - dot_r, sx + dot_r * 2, ty + dot_r], fill=hex_to_rgba(accent))
    d.text((sx + dot_r * 2 + gap, ty), title, font=f_lbl, fill=hex_to_rgba(th["on_surface_variant"]), anchor="lm")

    f_val = _fit_font(d, hero, max_width=max_w, start_size=hero_px * SS, min_size=15 * SS, weight="Black")
    d.text((cx, cy + val_dy * SS), hero, font=f_val, fill=hex_to_rgba(th["on_surface"]), anchor="mm")

    if unit:
        cu = _compact_unit(unit)
        f_u = _fit_font(d, cu, max_width=max_w * 0.92, start_size=int(unit_px * SS), min_size=9 * SS, weight="Medium")
        d.text((cx, cy + unit_dy * SS), cu, font=f_u, fill=hex_to_rgba(th["on_surface_variant"]), anchor="mm")


def _render_triple_metrics(
    d: ImageDraw.ImageDraw,
    blocks: Sequence[Tuple[str, str, float]],
    th: Dict[str, str],
    style: str,
) -> None:
    """Wear OS Tri-Sector Radial Dial: 3x 104° perimeter arcs + 2 circular + 1 bottom pill pod."""
    r_arc = 150 * SS
    w_arc = (12 if style == "expressive" else 8.5) * SS
    arc_specs = [
        (154.0, 104.0, 1),   # Top-Left: bottom-left -> top
        (282.0, 104.0, 1),   # Top-Right: top -> bottom-right
        (142.0, 104.0, -1),  # Bottom: left -> right along bottom
    ]
    for i, (st, sw, dr) in enumerate(arc_specs):
        p = max(0.0, min(100.0, float(blocks[i][2])))
        col, _, _ = _metric_colors(p, th, style)
        _draw_gauge_arc(d, r_arc, w_arc, st, sw, p, col, th["surface_container_high"], direction=dr, stop_dot=True)

    # Top-left & top-right circular pods (r=54)
    top_centers = [(103.0, 117.0), (217.0, 117.0)]
    r_pod = 54 * SS
    for i, (px, py) in enumerate(top_centers):
        cx, cy = px * SS, py * SS
        p = max(0.0, min(100.0, float(blocks[i][2])))
        title = _short_title(blocks[i][0])
        hero, unit = _split_value_unit(blocks[i][1])
        col, _, _ = _metric_colors(p, th, style)
        d.ellipse(
            [cx - r_pod, cy - r_pod, cx + r_pod, cy + r_pod],
            fill=hex_to_rgba(th["surface_container"], 235) if style == "expressive" else None,
            outline=hex_to_rgba(th["outline_variant"], 155 if style == "expressive" else 115),
            width=SS,
        )
        _draw_radial_pod_content(
            d, cx, cy, title, hero, unit, col, th,
            max_w=78 * SS, hero_px=29,
            title_dy=-26, val_dy=1, unit_dy=25,
            title_px=11.5, unit_px=11.5,
        )

    # Bottom wide stadium pill pod (176x80, radius=40)
    bx, by = 160.0 * SS, 224.0 * SS
    bw_half, bh_half = 88.0 * SS, 40.0 * SS
    p2 = max(0.0, min(100.0, float(blocks[2][2])))
    t2 = _short_title(blocks[2][0])
    h2, u2 = _split_value_unit(blocks[2][1])
    c2, _, _ = _metric_colors(p2, th, style)
    d.rounded_rectangle(
        [bx - bw_half, by - bh_half, bx + bw_half, by + bh_half],
        radius=bh_half,
        fill=hex_to_rgba(th["surface_container"], 235) if style == "expressive" else None,
        outline=hex_to_rgba(th["outline_variant"], 155 if style == "expressive" else 115),
        width=SS,
    )
    _draw_radial_pod_content(
        d, bx, by, t2, h2, u2, c2, th,
        max_w=146 * SS, hero_px=29,
        title_dy=-21, val_dy=3, unit_dy=25,
        title_px=12, unit_px=11.5,
    )


def _render_quad_metrics(
    d: ImageDraw.ImageDraw,
    blocks: Sequence[Tuple[str, str, float]],
    extra_count: int,
    th: Dict[str, str],
    style: str,
) -> None:
    """4-Quadrant Radial Complications: 4x 74° perimeter arcs + 4 circular pods + center hub."""
    r_arc = 150 * SS
    w_arc = (11 if style == "expressive" else 8) * SS
    quads = [
        # (cx_px, cy_px, arc_start, arc_sweep, arc_dir)
        (107.0, 107.0, 188.0, 74.0, 1),   # Top-Left
        (213.0, 107.0, 278.0, 74.0, 1),   # Top-Right
        (107.0, 213.0, 172.0, 74.0, -1),  # Bottom-Left
        (213.0, 213.0, 8.0, 74.0, 1),     # Bottom-Right
    ]
    r_pod = 48.5 * SS

    for i, (qx, qy, st, sw, dr) in enumerate(quads):
        label, text, pct = blocks[i]
        pct_c = max(0.0, min(100.0, float(pct)))
        title = _short_title(label)
        hero, unit = _split_value_unit(text)
        accent, _, _ = _metric_colors(pct_c, th, style)

        _draw_gauge_arc(d, r_arc, w_arc, st, sw, pct_c, accent, th["surface_container_high"], direction=dr, stop_dot=True)

        cx, cy = qx * SS, qy * SS
        d.ellipse(
            [cx - r_pod, cy - r_pod, cx + r_pod, cy + r_pod],
            fill=hex_to_rgba(th["surface_container"], 238) if style == "expressive" else None,
            outline=hex_to_rgba(th["outline_variant"], 155 if style == "expressive" else 115),
            width=SS,
        )
        _draw_radial_pod_content(
            d, cx, cy, title, hero, unit, accent, th,
            max_w=72 * SS, hero_px=26,
            title_dy=-24, val_dy=1, unit_dy=23,
            title_px=11, unit_px=11,
        )

    # Center hub tying the 4 quadrants together
    if extra_count > 0:
        rh = 18 * SS
        d.ellipse(
            [CENTER - rh, CENTER - rh, CENTER + rh, CENTER + rh],
            fill=hex_to_rgba(th["primary_container"], 255),
            outline=hex_to_rgba(th["lcd_bg"], 255),
            width=int(2.2 * SS),
        )
        f_ex = get_pil_font(12 * SS, weight="Black")
        d.text((CENTER, CENTER), f"+{extra_count}", font=f_ex, fill=hex_to_rgba(th["on_primary_container"]), anchor="mm")
    else:
        rh_out = 10 * SS
        rh_in = 4.2 * SS
        d.ellipse(
            [CENTER - rh_out, CENTER - rh_out, CENTER + rh_out, CENTER + rh_out],
            fill=hex_to_rgba(th["lcd_bg"], 255),
        )
        d.ellipse(
            [CENTER - rh_in, CENTER - rh_in, CENTER + rh_in, CENTER + rh_in],
            fill=hex_to_rgba(th["primary"] if style == "expressive" else th["outline_variant"], 220),
        )


def render_carousel_lcd(
    label: str,
    text: str,
    pct: float,
    slide_no: int,
    total: int,
    theme: Optional[Dict[str, str]] = None,
    lcd_style: str = "expressive",
) -> Image.Image:
    """Render an expressive single-metric carousel slide with M3 pill indicator dots."""
    th = theme or get_theme(DEFAULT_THEME_KEY)
    style = lcd_style if lcd_style in ("expressive", "minimal") else "expressive"
    pct_c = max(0.0, min(100.0, float(pct)))
    accent = pct_color(pct_c, th) if pct_c >= 65 else th["primary"]
    if style == "minimal":
        accent = pct_color(pct_c, th)

    img = _draw_lcd_backdrop(
        th,
        glow_color=accent if style == "expressive" else th["surface_container_high"],
        glow_strength=0.25 if style == "expressive" else 0.10,
    )
    d = ImageDraw.Draw(img)

    r_gauge = 144 * SS
    w_gauge = (18 if style == "expressive" else 11) * SS
    start_deg = 135.0
    sweep_total = 270.0
    active_sweep = sweep_total * (pct_c / 100.0)

    _draw_arc_round_caps(
        d, CENTER, CENTER, r_gauge, w_gauge, start_deg, sweep_total,
        fill=hex_to_rgba(th["surface_container_high"], 255),
    )
    if active_sweep > 0.6:
        _draw_arc_round_caps(
            d, CENTER, CENTER, r_gauge, w_gauge, start_deg, active_sweep,
            fill=hex_to_rgba(accent, 255),
        )
    if pct_c < 96.0:
        end_rad = math.radians(start_deg + sweep_total)
        rm = r_gauge - w_gauge / 2.0
        dx, dy = CENTER + rm * math.cos(end_rad), CENTER + rm * math.sin(end_rad)
        dr = 3.2 * SS
        d.ellipse([dx - dr, dy - dr, dx + dr, dy + dr], fill=hex_to_rgba(accent, 210))

    # Top tonal pill chip with label
    title, subtitle = _split_label(label)
    chip_text = f"{title} · {subtitle}" if subtitle else title
    f_chip = _fit_font(d, chip_text, max_width=192 * SS, start_size=13 * SS, min_size=10 * SS, weight="SemiBold")
    _draw_pill_badge(
        d, CENTER, 94 * SS, chip_text, f_chip,
        bg_color=th["primary_container"] if style == "expressive" else th["surface_container_high"],
        fg_color=th["on_primary_container"] if style == "expressive" else th["on_surface"],
        pad_x=12, pad_y=4.5,
    )

    # Giant split hero number + unit below
    hero, unit = _split_value_unit(text)
    if unit:
        f_val = _fit_font(d, hero, max_width=192 * SS, start_size=68 * SS, min_size=30 * SS, weight="Black")
        d.text((CENTER, 150 * SS), hero, font=f_val, fill=hex_to_rgba(th["on_surface"]), anchor="mm")
        f_unit = _fit_font(d, unit, max_width=176 * SS, start_size=18 * SS, min_size=12 * SS, weight="SemiBold")
        d.text((CENTER, 194 * SS), unit, font=f_unit, fill=hex_to_rgba(th["on_surface_variant"]), anchor="mm")
        pct_y = 228 * SS
    else:
        f_val = _fit_font(d, text, max_width=208 * SS, start_size=58 * SS, min_size=26 * SS, weight="Black")
        d.text((CENTER, 160 * SS), text, font=f_val, fill=hex_to_rgba(th["on_surface"]), anchor="mm")
        pct_y = 212 * SS

    # Percentage pill
    f_pct = get_pil_font(15 * SS, weight="Bold")
    pct_bg = blend_hex(th["surface_container_high"], accent, 0.28)
    _draw_pill_badge(
        d, CENTER, pct_y, f"{pct_c:.0f}%", f_pct,
        bg_color=pct_bg, fg_color=accent, pad_x=15, pad_y=4.0,
    )

    # M3 Expressive carousel dots at bottom
    total_i = max(1, int(total))
    cur_i = max(1, min(total_i, int(slide_no)))
    dots_y = 264 * SS
    if total_i <= 8:
        active_w = 18 * SS
        dot_s = 6 * SS
        gap = 6 * SS
        total_w = active_w + (total_i - 1) * dot_s + (total_i - 1) * gap
        x_cur = CENTER - total_w / 2.0
        for idx in range(1, total_i + 1):
            is_act = idx == cur_i
            w_item = active_w if is_act else dot_s
            col = th["primary"] if is_act else th["outline_variant"]
            d.rounded_rectangle(
                [x_cur, dots_y - dot_s / 2.0, x_cur + w_item, dots_y + dot_s / 2.0],
                radius=dot_s / 2.0,
                fill=hex_to_rgba(col, 255),
            )
            x_cur += w_item + gap
    else:
        f_pg = get_pil_font(12 * SS, weight="SemiBold")
        _draw_pill_badge(
            d, CENTER, dots_y, f"{cur_i} / {total_i}", f_pg,
            bg_color=th["surface_container_high"], fg_color=th["on_surface_variant"],
            pad_x=10, pad_y=3.5,
        )

    return _downscale(img)


def render_clock_lcd(
    theme: Optional[Dict[str, str]] = None,
    lcd_style: str = "expressive",
) -> Image.Image:
    """Render a Wear OS / Material 3 Expressive circular clock face with seconds sweep."""
    th = theme or get_theme(DEFAULT_THEME_KEY)
    style = lcd_style if lcd_style in ("expressive", "minimal") else "expressive"

    now = time.localtime()
    weekdays = ("ПОНЕДІЛОК", "ВІВТОРОК", "СЕРЕДА", "ЧЕТВЕР", "П'ЯТНИЦЯ", "СУБОТА", "НЕДІЛЯ")
    sec = now.tm_sec

    img = _draw_lcd_backdrop(
        th,
        glow_color=th["primary_container"] if style == "expressive" else th["surface_container_high"],
        glow_strength=0.28 if style == "expressive" else 0.10,
    )
    d = ImageDraw.Draw(img)

    # Outer seconds progress arc
    r_sec = 148 * SS
    w_sec = 6.5 * SS
    _draw_arc_round_caps(
        d, CENTER, CENTER, r_sec, w_sec, 0.0, 359.8,
        fill=hex_to_rgba(th["surface_container_high"], 190),
        draw_caps=False,
    )
    sec_sweep = (sec / 60.0) * 360.0
    if sec_sweep > 0.6:
        _draw_arc_round_caps(
            d, CENTER, CENTER, r_sec, w_sec, -90.0, sec_sweep,
            fill=hex_to_rgba(th["primary"], 255),
        )
    # Glowing tip dot at current second
    ang = math.radians(-90.0 + sec_sweep)
    rm = r_sec - w_sec / 2.0
    tx, ty = CENTER + rm * math.cos(ang), CENTER + rm * math.sin(ang)
    tr_outer = 6.0 * SS
    tr_inner = 3.2 * SS
    d.ellipse([tx - tr_outer, ty - tr_outer, tx + tr_outer, ty + tr_outer], fill=hex_to_rgba(th["primary"], 90))
    d.ellipse([tx - tr_inner, ty - tr_inner, tx + tr_inner, ty + tr_inner], fill=hex_to_rgba(th["on_primary_container"], 255))

    # Subtle quarter tick markers
    if style == "expressive":
        for deg in (0, 90, 180, 270):
            rr = math.radians(deg)
            p1r = 132 * SS
            p2r = 137 * SS
            d.line(
                [
                    (CENTER + p1r * math.cos(rr), CENTER + p1r * math.sin(rr)),
                    (CENTER + p2r * math.cos(rr), CENTER + p2r * math.sin(rr)),
                ],
                fill=hex_to_rgba(th["outline_variant"], 180),
                width=int(2.2 * SS),
            )

    # Top weekday tonal pill chip
    f_day = get_pil_font(12 * SS, weight="Bold")
    _draw_pill_badge(
        d, CENTER, 92 * SS, weekdays[now.tm_wday], f_day,
        bg_color=th["primary_container"] if style == "expressive" else th["surface_container_high"],
        fg_color=th["on_primary_container"] if style == "expressive" else th["on_surface_variant"],
        pad_x=14, pad_y=4.5,
    )

    # Center giant HH : MM with accent-tinted colon
    hh = time.strftime("%H", now)
    mm = time.strftime("%M", now)
    f_time = get_pil_font(78 * SS, weight="Black")
    f_colon = get_pil_font(74 * SS, weight="Bold")
    bb_h = d.textbbox((0, 0), hh, font=f_time)
    bb_c = d.textbbox((0, 0), ":", font=f_colon)
    bb_m = d.textbbox((0, 0), mm, font=f_time)
    w_h = bb_h[2] - bb_h[0]
    w_c = bb_c[2] - bb_c[0]
    w_m = bb_m[2] - bb_m[0]
    gap = 6 * SS
    tot = w_h + w_c + w_m + gap * 2
    x0 = CENTER - tot / 2.0
    cy_t = 158 * SS
    d.text((x0 + w_h / 2.0, cy_t), hh, font=f_time, fill=hex_to_rgba(th["on_surface"]), anchor="mm")
    d.text((x0 + w_h + gap + w_c / 2.0, cy_t - 4 * SS), ":", font=f_colon, fill=hex_to_rgba(th["primary"]), anchor="mm")
    d.text((x0 + w_h + gap * 2 + w_c + w_m / 2.0, cy_t), mm, font=f_time, fill=hex_to_rgba(th["on_surface"]), anchor="mm")

    # Bottom date + seconds pill
    f_date = get_pil_font(20 * SS, weight="Medium")
    d.text(
        (CENTER, 214 * SS),
        time.strftime("%d.%m.%Y", now),
        font=f_date,
        fill=hex_to_rgba(th["on_surface_variant"]),
        anchor="mm",
    )
    f_sec = get_pil_font(12 * SS, weight="Bold")
    _draw_pill_badge(
        d, CENTER, 250 * SS, f":{sec:02d}", f_sec,
        bg_color=th["surface_container_high"], fg_color=th["primary"],
        pad_x=11, pad_y=3.5,
    )

    return _downscale(img)


def render_web_placeholder_lcd(
    url: str,
    theme: Optional[Dict[str, str]] = None,
    lcd_style: str = "expressive",
) -> Image.Image:
    """Render an expressive placeholder frame for Web mode when the engine is stopped."""
    from urllib.parse import urlparse

    th = theme or get_theme(DEFAULT_THEME_KEY)
    style = lcd_style if lcd_style in ("expressive", "minimal") else "expressive"

    img = _draw_lcd_backdrop(
        th,
        glow_color=th["primary_container"] if style == "expressive" else th["surface_container_high"],
        glow_strength=0.26 if style == "expressive" else 0.12,
    )
    d = ImageDraw.Draw(img)

    # Subtle globe icon ring
    r_icon = 36 * SS
    ic_y = 114 * SS
    if style == "expressive":
        d.ellipse(
            [CENTER - r_icon, ic_y - r_icon, CENTER + r_icon, ic_y + r_icon],
            fill=hex_to_rgba(th["primary_container"], 255),
        )
    rg = 19 * SS
    fg_ico = th["on_primary_container"] if style == "expressive" else th["primary"]
    d.ellipse([CENTER - rg, ic_y - rg, CENTER + rg, ic_y + rg], outline=hex_to_rgba(fg_ico), width=int(2.4 * SS))
    d.ellipse([CENTER - rg * 0.44, ic_y - rg, CENTER + rg * 0.44, ic_y + rg], outline=hex_to_rgba(fg_ico), width=int(2.0 * SS))
    d.line([(CENTER - rg, ic_y), (CENTER + rg, ic_y)], fill=hex_to_rgba(fg_ico), width=int(2.0 * SS))

    # Mode badge
    f_badge = get_pil_font(12 * SS, weight="Bold")
    _draw_pill_badge(
        d, CENTER, 174 * SS, "ВЕБ-РЕЖИМ", f_badge,
        bg_color=th["surface_container_high"], fg_color=th["primary"],
        pad_x=13, pad_y=4.5,
    )

    clean = (url or "").strip()
    if clean:
        parsed = urlparse(clean if "://" in clean else f"https://{clean}")
        host = parsed.netloc or clean
        path = parsed.path if parsed.path not in ("", "/") else ""
        disp = f"{host}{path}"
        if len(disp) > 26:
            disp = disp[:25] + "…"
        f_host = _fit_font(d, disp, max_width=230 * SS, start_size=18 * SS, min_size=12 * SS, weight="Bold")
        d.text((CENTER, 214 * SS), disp, font=f_host, fill=hex_to_rgba(th["on_surface"]), anchor="mm")
        sub_txt = "Запусти для живого показу"
    else:
        f_host = get_pil_font(16 * SS, weight="SemiBold")
        d.text((CENTER, 214 * SS), "URL не вказано", font=f_host, fill=hex_to_rgba(th["on_surface"]), anchor="mm")
        sub_txt = "Введи адресу сторінки"

    f_sub = get_pil_font(12 * SS, weight="Medium")
    d.text((CENTER, 242 * SS), sub_txt, font=f_sub, fill=hex_to_rgba(th["on_surface_variant"]), anchor="mm")

    return _downscale(img)


# ---------------------------------------------------------------------------
# App & Tray Icon Master
# ---------------------------------------------------------------------------

def _icon_master(theme: Optional[Dict[str, str]] = None) -> Image.Image:
    """256x256 anti-aliased M3 Expressive icon (circle with dual-tone gauge arc & 3 bars)."""
    th = theme or get_theme(DEFAULT_THEME_KEY)
    S = 512  # 2x supersampled -> 256x256
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Dark rounded squircle backdrop
    pad = 22
    d.rounded_rectangle(
        [pad, pad, S - pad, S - pad],
        radius=128,
        fill=hex_to_rgba(th["surface_container_low"], 255),
        outline=hex_to_rgba(th["outline_variant"], 220),
        width=6,
    )

    cx = cy = S / 2.0
    r_arc = 178
    w_arc = 28
    # Background ring track
    _draw_arc_round_caps(
        d, cx, cy, r_arc, w_arc, 135.0, 270.0,
        fill=hex_to_rgba(th["surface_container_highest"], 255),
    )
    # Dual-tone expressive arc with crisp M3 segment gap
    _draw_arc_round_caps(
        d, cx, cy, r_arc, w_arc, 135.0, 132.0,
        fill=hex_to_rgba(th["primary"], 255),
    )
    _draw_arc_round_caps(
        d, cx, cy, r_arc, w_arc, 285.0, 82.0,
        fill=hex_to_rgba(th["ok"], 255),
    )

    # 3 crisp centered telemetry bars inside the ring
    bar_h = 26
    max_w = 184
    bars = [
        (0.86, th["primary"]),
        (0.62, th["ok"]),
        (0.44, th["warn"]),
    ]
    start_y = cy - 52
    step_y = 48
    for i, (frac, col) in enumerate(bars):
        y0 = start_y + i * step_y - bar_h / 2
        y1 = y0 + bar_h
        x0 = cx - max_w / 2
        d.rounded_rectangle([x0, y0, x0 + max_w, y1], radius=bar_h / 2, fill=hex_to_rgba(th["surface_container_highest"], 255))
        d.rounded_rectangle([x0, y0, x0 + max_w * frac, y1], radius=bar_h / 2, fill=hex_to_rgba(col, 255))

    return img.resize((256, 256), Image.LANCZOS)


def make_icon_image(theme: Optional[Dict[str, str]] = None) -> Image.Image:
    """64x64 RGBA icon suitable for pystray and window header."""
    return _icon_master(theme).resize((64, 64), Image.LANCZOS)
