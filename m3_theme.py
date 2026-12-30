"""Material 3 Expressive color roles, tonal palettes, and variable typography."""

from __future__ import annotations

import os
import sys
from typing import Dict, Tuple

from PIL import ImageFont


def _resource_path(rel: str) -> str:
    """Resolve bundled resource path in dev, PyInstaller _MEIPASS, or _internal."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = os.path.join(meipass, rel)
        if os.path.exists(candidate):
            return candidate

    base_dir = os.path.dirname(os.path.abspath(__file__))
    direct = os.path.join(base_dir, rel)
    if os.path.exists(direct):
        return direct

    internal = os.path.join(base_dir, "_internal", rel)
    if os.path.exists(internal):
        return internal

    return direct


ROBOTO_PATH = _resource_path(os.path.join("fonts", "Roboto.ttf"))
UI_FONT = "Segoe UI"


def register_ui_font() -> str:
    """Register bundled variable Roboto.ttf privately for GDI / Tkinter on Windows."""
    global UI_FONT
    try:
        import ctypes

        if os.path.exists(ROBOTO_PATH):
            added = ctypes.windll.gdi32.AddFontResourceExW(ROBOTO_PATH, 0x10, 0)
            if added:
                UI_FONT = "Roboto"
                return UI_FONT
    except Exception:
        pass
    UI_FONT = "Segoe UI"
    return UI_FONT


_VALID_WEIGHTS = {
    "Thin",
    "ExtraLight",
    "Light",
    "Regular",
    "Medium",
    "SemiBold",
    "Bold",
    "ExtraBold",
    "Black",
}

_pil_font_cache: Dict[Tuple[int, str, bool], ImageFont.FreeTypeFont] = {}


def get_pil_font(
    px_size: int,
    weight: str = "Regular",
    condensed: bool = False,
) -> ImageFont.ImageFont:
    """Load cached variable Roboto.ttf font with exact weight and optional condensed axis."""
    sz = max(6, int(round(px_size)))
    w = weight if weight in _VALID_WEIGHTS else "Regular"
    key = (sz, w, bool(condensed))
    cached = _pil_font_cache.get(key)
    if cached is not None:
        return cached

    font_obj = None
    if os.path.exists(ROBOTO_PATH):
        try:
            f = ImageFont.truetype(ROBOTO_PATH, sz)
            var_name = f"Condensed {w}" if condensed else w
            try:
                f.set_variation_by_name(var_name)
            except Exception:
                try:
                    f.set_variation_by_name(w)
                except Exception:
                    pass
            font_obj = f
        except OSError:
            font_obj = None

    if font_obj is None:
        is_bold = w in {"SemiBold", "Bold", "ExtraBold", "Black"}
        names = (
            ("segoeuib.ttf", "arialbd.ttf", "consolab.ttf", "arial.ttf")
            if is_bold
            else ("segoeui.ttf", "arial.ttf", "consola.ttf", "arialbd.ttf")
        )
        fonts_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        for name in names:
            p = os.path.join(fonts_dir, name)
            if os.path.exists(p):
                try:
                    font_obj = ImageFont.truetype(p, sz)
                    break
                except OSError:
                    continue

    if font_obj is None:
        font_obj = ImageFont.load_default()

    _pil_font_cache[key] = font_obj
    return font_obj


# ---------------------------------------------------------------------------
# Color utilities
# ---------------------------------------------------------------------------

def hex_to_rgb(hx: str) -> Tuple[int, int, int]:
    s = hx.lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def hex_to_rgba(hx: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    r, g, b = hex_to_rgb(hx)
    return (r, g, b, max(0, min(255, int(alpha))))


def rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(round(v)))) for v in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def blend_hex(c1: str, c2: str, t: float) -> str:
    """Linearly interpolate between two hex colors (t=0 -> c1, t=1 -> c2)."""
    t = max(0.0, min(1.0, float(t)))
    r1, g1, b1 = hex_to_rgb(c1)
    r2, g2, b2 = hex_to_rgb(c2)
    return rgb_to_hex((
        r1 + (r2 - r1) * t,
        g1 + (g2 - g1) * t,
        b1 + (b2 - b1) * t,
    ))


# ---------------------------------------------------------------------------
# 5 Curated Material 3 Expressive Dark Tonal Palettes
# ---------------------------------------------------------------------------

THEME_ORDER = ("iris", "mint", "coral", "amber", "cobalt")

THEMES: Dict[str, Dict[str, str]] = {
    "iris": {
        "name": "Ірис",
        "swatch": "#B89BFF",
        "surface": "#111016",
        "surface_container_lowest": "#0A090E",
        "surface_container_low": "#181620",
        "surface_container": "#1F1D29",
        "surface_container_high": "#2A2736",
        "surface_container_highest": "#363245",
        "on_surface": "#ECE7F5",
        "on_surface_variant": "#BDB5CC",
        "outline": "#938B9F",
        "outline_variant": "#443E54",
        "primary": "#D0BCFF",
        "on_primary": "#33186E",
        "primary_container": "#4B3587",
        "on_primary_container": "#ECDCFF",
        "secondary": "#CEC2DC",
        "secondary_container": "#494059",
        "on_secondary_container": "#EADDF8",
        "tertiary": "#F4B4CE",
        "tertiary_container": "#613248",
        "on_tertiary_container": "#FFD8E7",
        "error": "#FFB4AB",
        "on_error": "#690005",
        "error_container": "#5E1A1E",
        "on_error_container": "#FFDAD6",
        "ok": "#6CE08A",
        "warn": "#FFC86B",
        "crit": "#FF7B89",
        "lcd_bg": "#08070C",
    },
    "mint": {
        "name": "М'ята",
        "swatch": "#5CE1A8",
        "surface": "#0E1311",
        "surface_container_lowest": "#080C0A",
        "surface_container_low": "#141C19",
        "surface_container": "#1A2420",
        "surface_container_high": "#24302B",
        "surface_container_highest": "#2F3D37",
        "on_surface": "#E3EFEA",
        "on_surface_variant": "#AFC4BC",
        "outline": "#839990",
        "outline_variant": "#394A43",
        "primary": "#6FE4B2",
        "on_primary": "#003824",
        "primary_container": "#13523B",
        "on_primary_container": "#C2FBE0",
        "secondary": "#B2CDC1",
        "secondary_container": "#334C42",
        "on_secondary_container": "#CEE9DC",
        "tertiary": "#8FD1EE",
        "tertiary_container": "#194C61",
        "on_tertiary_container": "#CBEFFF",
        "error": "#FFB4AB",
        "on_error": "#690005",
        "error_container": "#5E1A1E",
        "on_error_container": "#FFDAD6",
        "ok": "#6CE08A",
        "warn": "#FFC86B",
        "crit": "#FF7B89",
        "lcd_bg": "#070B09",
    },
    "coral": {
        "name": "Корал",
        "swatch": "#FF8E82",
        "surface": "#151010",
        "surface_container_lowest": "#0D0909",
        "surface_container_low": "#1E1616",
        "surface_container": "#261D1E",
        "surface_container_high": "#332728",
        "surface_container_highest": "#413234",
        "on_surface": "#F4E7E6",
        "on_surface_variant": "#CEB7B5",
        "outline": "#9F8B89",
        "outline_variant": "#523F40",
        "primary": "#FFA89E",
        "on_primary": "#58110B",
        "primary_container": "#782A22",
        "on_primary_container": "#FFDAD5",
        "secondary": "#E2BEBA",
        "secondary_container": "#593E3C",
        "on_secondary_container": "#FFDCDA",
        "tertiary": "#F5C67E",
        "tertiary_container": "#614415",
        "on_tertiary_container": "#FFE3B7",
        "error": "#FFB4AB",
        "on_error": "#690005",
        "error_container": "#5E1A1E",
        "on_error_container": "#FFDAD6",
        "ok": "#6CE08A",
        "warn": "#FFC86B",
        "crit": "#FF7B89",
        "lcd_bg": "#0C0808",
    },
    "amber": {
        "name": "Бурштин",
        "swatch": "#FFCA64",
        "surface": "#14110C",
        "surface_container_lowest": "#0C0A07",
        "surface_container_low": "#1D1912",
        "surface_container": "#252017",
        "surface_container_high": "#322B1F",
        "surface_container_highest": "#403728",
        "on_surface": "#F2EBDF",
        "on_surface_variant": "#CBBFA9",
        "outline": "#9D917B",
        "outline_variant": "#4E4535",
        "primary": "#FFD27D",
        "on_primary": "#422B00",
        "primary_container": "#604204",
        "on_primary_container": "#FFE7BA",
        "secondary": "#DAC59F",
        "secondary_container": "#54452B",
        "on_secondary_container": "#F7E2BC",
        "tertiary": "#B3D998",
        "tertiary_container": "#365423",
        "on_tertiary_container": "#D4F4BB",
        "error": "#FFB4AB",
        "on_error": "#690005",
        "error_container": "#5E1A1E",
        "on_error_container": "#FFDAD6",
        "ok": "#6CE08A",
        "warn": "#FFC86B",
        "crit": "#FF7B89",
        "lcd_bg": "#0B0906",
    },
    "cobalt": {
        "name": "Кобальт",
        "swatch": "#6EB5FF",
        "surface": "#0E1218",
        "surface_container_lowest": "#080B0F",
        "surface_container_low": "#141A23",
        "surface_container": "#1B222E",
        "surface_container_high": "#252E3D",
        "surface_container_highest": "#303B4E",
        "on_surface": "#E4EBF5",
        "on_surface_variant": "#B0BDD0",
        "outline": "#8392A8",
        "outline_variant": "#39465B",
        "primary": "#8DC6FF",
        "on_primary": "#00305C",
        "primary_container": "#12487A",
        "on_primary_container": "#CFE6FF",
        "secondary": "#B6C8DF",
        "secondary_container": "#36475C",
        "on_secondary_container": "#D4E5FB",
        "tertiary": "#C6B4FF",
        "tertiary_container": "#43347A",
        "on_tertiary_container": "#E5DCFF",
        "error": "#FFB4AB",
        "on_error": "#690005",
        "error_container": "#5E1A1E",
        "on_error_container": "#FFDAD6",
        "ok": "#6CE08A",
        "warn": "#FFC86B",
        "crit": "#FF7B89",
        "lcd_bg": "#07090D",
    },
}

DEFAULT_THEME_KEY = "iris"


def get_theme(key: str | None) -> Dict[str, str]:
    if key in THEMES:
        return THEMES[key]
    return THEMES[DEFAULT_THEME_KEY]


def pct_color(pct: float, theme: Dict[str, str] | None = None) -> str:
    """Semantic telemetry color: green (<60), amber (60..85), coral-red (>85)."""
    th = theme or THEMES[DEFAULT_THEME_KEY]
    if pct > 85:
        return th["crit"]
    if pct >= 60:
        return th["warn"]
    return th["ok"]


def pct_color_expressive(pct: float, theme: Dict[str, str] | None = None) -> str:
    """Expressive telemetry color: theme primary for normal load, warn/crit under pressure."""
    th = theme or THEMES[DEFAULT_THEME_KEY]
    if pct > 85:
        return th["crit"]
    if pct >= 68:
        return th["warn"]
    return th["primary"]
