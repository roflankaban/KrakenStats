"""High-DPI 2x supersampled Material 3 Expressive widget kit for Tkinter."""

from __future__ import annotations

import math
import tkinter as tk
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageTk

from m3_theme import (
    THEME_ORDER,
    THEMES,
    UI_FONT,
    blend_hex,
    get_pil_font,
    hex_to_rgb,
    hex_to_rgba,
)

SS = 2


class UIScale:
    """Tracks Windows DPI scale factor and converts dp -> physical px."""

    def __init__(self, scale: float = 1.0) -> None:
        self.scale = max(1.0, min(1.75, float(scale)))

    @classmethod
    def from_root(cls, root: tk.Misc) -> "UIScale":
        try:
            ppi = float(root.winfo_fpixels("1i"))
            return cls(ppi / 96.0)
        except Exception:
            return cls(1.0)

    def dp(self, v: float) -> int:
        return max(1, int(round(v * self.scale)))

    def dpf(self, v: float) -> float:
        return float(v) * self.scale


def _pil_to_tk(img: Image.Image, target_w: int, target_h: int) -> ImageTk.PhotoImage:
    tw = max(1, int(target_w))
    th = max(1, int(target_h))
    if img.size != (tw, th):
        img = img.resize((tw, th), Image.LANCZOS)
    return ImageTk.PhotoImage(img)


def _rrect_corners(
    draw: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    radii: Tuple[float, float, float, float],
    fill=None,
    outline=None,
    width: int = 0,
) -> None:
    """Draw a rounded rectangle with independent corner radii (TL, TR, BR, BL)."""
    w = max(1.0, x1 - x0)
    h = max(1.0, y1 - y0)
    cap = min(w, h) / 2.0
    tl, tr, br, bl = (max(0.0, min(cap, r)) for r in radii)

    if tl == tr == br == bl:
        draw.rounded_rectangle([x0, y0, x1, y1], radius=tl, fill=fill, outline=outline, width=width)
        return

    # Build smooth polygon via quarter-circle arcs
    steps = 8
    pts: List[Tuple[float, float]] = []

    def arc(cx: float, cy: float, r: float, a0: float, a1: float) -> None:
        if r <= 0.2:
            pts.append((cx, cy))
            return
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * (i / steps))
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))

    arc(x1 - tr, y0 + tr, tr, -90, 0)
    arc(x1 - br, y1 - br, br, 0, 90)
    arc(x0 + bl, y1 - bl, bl, 90, 180)
    arc(x0 + tl, y0 + tl, tl, 180, 270)

    if fill is not None:
        draw.polygon(pts, fill=fill)
    if outline is not None and width > 0:
        pts_closed = pts + [pts[0]]
        draw.line(pts_closed, fill=outline, width=width, joint="curve")


# ---------------------------------------------------------------------------
# Crisp geometric vector icon renderer (drawn at 2x supersampled canvas)
# ---------------------------------------------------------------------------

def draw_icon(
    draw: ImageDraw.ImageDraw,
    name: str,
    cx: float,
    cy: float,
    size: float,
    color,
    stroke: float = 2.0,
) -> None:
    s = size / 2.0
    w = max(1, int(round(stroke)))
    c = color

    if name == "play":
        pts = [(cx - s * 0.45, cy - s * 0.68), (cx + s * 0.72, cy), (cx - s * 0.45, cy + s * 0.68)]
        draw.polygon(pts, fill=c)
    elif name == "stop":
        r = s * 0.62
        draw.rounded_rectangle([cx - r, cy - r, cx + r, cy + r], radius=s * 0.22, fill=c)
    elif name == "check":
        pts = [(cx - s * 0.62, cy + s * 0.04), (cx - s * 0.16, cy + s * 0.48), (cx + s * 0.65, cy - s * 0.44)]
        draw.line(pts, fill=c, width=max(2, int(round(stroke * 1.15))), joint="curve")
    elif name == "close":
        r = s * 0.50
        draw.line([(cx - r, cy - r), (cx + r, cy + r)], fill=c, width=w)
        draw.line([(cx + r, cy - r), (cx - r, cy + r)], fill=c, width=w)
    elif name == "minimize":
        r = s * 0.54
        draw.line([(cx - r, cy + s * 0.08), (cx + r, cy + s * 0.08)], fill=c, width=w)
    elif name == "plus":
        r = s * 0.50
        draw.line([(cx - r, cy), (cx + r, cy)], fill=c, width=w)
        draw.line([(cx, cy - r), (cx, cy + r)], fill=c, width=w)
    elif name == "minus":
        r = s * 0.50
        draw.line([(cx - r, cy), (cx + r, cy)], fill=c, width=w)
    elif name == "brightness":
        rc = s * 0.36
        draw.ellipse([cx - rc, cy - rc, cx + rc, cy + rc], fill=c)
        r0, r1 = s * 0.56, s * 0.80
        for i in range(8):
            a = math.radians(i * 45)
            ca, sa = math.cos(a), math.sin(a)
            draw.line(
                [(cx + ca * r0, cy + sa * r0), (cx + ca * r1, cy + sa * r1)],
                fill=c,
                width=max(2, int(round(stroke * 0.9))),
            )
    elif name == "rotate":
        r = s * 0.72
        draw.arc([cx - r, cy - r, cx + r, cy + r], start=-65, end=215, fill=c, width=w)
        # Arrowhead at -65 deg
        ang = math.radians(-65)
        ax = cx + r * math.cos(ang)
        ay = cy + r * math.sin(ang)
        draw.polygon(
            [
                (ax + s * 0.12, ay + s * 0.18),
                (ax - s * 0.34, ay + s * 0.08),
                (ax - s * 0.04, ay - s * 0.32),
            ],
            fill=c,
        )
    elif name == "metrics":
        # 3 crisp bars
        bw = s * 0.34
        gap = s * 0.22
        xs = [cx - bw - gap, cx - bw / 2, cx + gap]
        heights = [0.68, 1.15, 0.92]
        yb = cy + s * 0.62
        for x, h in zip(xs, heights):
            draw.rounded_rectangle([x, yb - s * h, x + bw, yb], radius=bw * 0.4, fill=c)
    elif name == "carousel":
        # Center rounded card + tiny side hints
        draw.rounded_rectangle([cx - s * 0.52, cy - s * 0.56, cx + s * 0.52, cy + s * 0.40], radius=s * 0.18, outline=c, width=w)
        draw.line([(cx - s * 0.78, cy - s * 0.30), (cx - s * 0.78, cy + s * 0.18)], fill=c, width=w)
        draw.line([(cx + s * 0.78, cy - s * 0.30), (cx + s * 0.78, cy + s * 0.18)], fill=c, width=w)
        draw.rounded_rectangle([cx - s * 0.26, cy + s * 0.58, cx + s * 0.08, cy + s * 0.76], radius=s * 0.09, fill=c)
        dr = s * 0.09
        draw.ellipse([cx + s * 0.18, cy + s * 0.58, cx + s * 0.18 + dr * 2, cy + s * 0.58 + dr * 2], fill=c)
    elif name == "clock":
        r = s * 0.76
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c, width=w)
        draw.line([(cx, cy), (cx, cy - s * 0.42)], fill=c, width=w)
        draw.line([(cx, cy), (cx + s * 0.32, cy + s * 0.16)], fill=c, width=w)
    elif name == "web":
        r = s * 0.76
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c, width=w)
        draw.ellipse([cx - r * 0.42, cy - r, cx + r * 0.42, cy + r], outline=c, width=max(1, int(w * 0.85)))
        draw.line([(cx - r, cy), (cx + r, cy)], fill=c, width=max(1, int(w * 0.85)))
    elif name == "folder":
        pts = [
            (cx - s * 0.78, cy - s * 0.52),
            (cx - s * 0.20, cy - s * 0.52),
            (cx - s * 0.02, cy - s * 0.26),
            (cx + s * 0.78, cy - s * 0.26),
            (cx + s * 0.78, cy + s * 0.56),
            (cx - s * 0.78, cy + s * 0.56),
        ]
        draw.polygon(pts, outline=c, width=w)
    elif name == "reset":
        r = s * 0.68
        draw.arc([cx - r, cy - r, cx + r, cy + r], start=130, end=420, fill=c, width=w)
        draw.polygon(
            [(cx - s * 0.68, cy - s * 0.12), (cx - s * 0.32, cy - s * 0.56), (cx - s * 0.22, cy - s * 0.08)],
            fill=c,
        )
    elif name == "device":
        r = s * 0.72
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c, width=w)
        ri = s * 0.34
        draw.ellipse([cx - ri, cy - ri, cx + ri, cy + ri], outline=c, width=max(1, int(w * 0.85)))
    elif name == "settings":
        r = s * 0.42
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=c, width=w)
        for i in range(6):
            a = math.radians(i * 60)
            p1 = (cx + s * 0.50 * math.cos(a), cy + s * 0.50 * math.sin(a))
            p2 = (cx + s * 0.80 * math.cos(a), cy + s * 0.80 * math.sin(a))
            draw.line([p1, p2], fill=c, width=w)


# ---------------------------------------------------------------------------
# M3Card — Anti-aliased rounded container with inner tk.Frame body
# ---------------------------------------------------------------------------

class M3Card(tk.Canvas):
    """Anti-aliased Material 3 rounded container card hosting `self.body`."""

    def __init__(
        self,
        parent: tk.Misc,
        theme: Dict[str, str],
        ui: UIScale,
        radius: float = 24,
        pad_x: float = 16,
        pad_y: float = 14,
        role: str = "surface_container",
        border: bool = True,
        outer_bg: Optional[str] = None,
        fill_height: bool = False,
    ) -> None:
        self._theme = theme
        self._ui = ui
        self._radius = radius
        self._pad_x = ui.dp(pad_x)
        self._pad_y = ui.dp(pad_y)
        self._role = role
        self._border = border
        self._fill_height = fill_height
        self._outer_bg = outer_bg or theme["surface"]
        self._photo: Optional[ImageTk.PhotoImage] = None
        self._size = (0, 0)

        super().__init__(
            parent,
            bg=self._outer_bg,
            highlightthickness=0,
            bd=0,
            width=1,
            height=1,
        )
        self.body = tk.Frame(self, bg=theme[role], bd=0, highlightthickness=0)
        self._win_id = self.create_window(self._pad_x, self._pad_y, anchor="nw", window=self.body)
        self.bind("<Configure>", self._on_configure)
        self.body.bind("<Configure>", self._sync_height)
        self.after_idle(self._sync_height)

    def _sync_height(self, _event=None) -> None:
        req_h = self.body.winfo_reqheight() + self._pad_y * 2
        if req_h <= self._pad_y * 2:
            return
        cur_h = int(float(self.cget("height") or 0))
        if abs(req_h - cur_h) >= 1:
            self.configure(height=req_h)

    def set_min_height(self, h_dp: float) -> None:
        self.configure(height=self._ui.dp(h_dp))

    def _on_configure(self, event) -> None:
        w, h = event.width, event.height
        if w < 10 or h < 10:
            return
        inner_w = max(1, w - self._pad_x * 2)
        if self._fill_height:
            inner_h = max(1, h - self._pad_y * 2)
            self.itemconfigure(self._win_id, width=inner_w, height=inner_h)
        else:
            self.itemconfigure(self._win_id, width=inner_w)
            self.after_idle(self._sync_height)
        if (w, h) != self._size:
            self._size = (w, h)
            self._redraw(w, h)

    def _redraw(self, w: Optional[int] = None, h: Optional[int] = None) -> None:
        if w is None or h is None:
            w = max(1, self.winfo_width())
            h = max(1, self.winfo_height())
        if w < 8 or h < 8:
            return
        th = self._theme
        fill_hex = th[self._role]
        bg_hex = self._outer_bg
        self.configure(bg=bg_hex)
        self.body.configure(bg=fill_hex)

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(bg_hex, 255))
        d = ImageDraw.Draw(img)
        r = self._ui.dpf(self._radius) * SS
        stroke_col = hex_to_rgba(th["outline_variant"], 150) if self._border else None
        pad = 1
        d.rounded_rectangle(
            [pad, pad, sw - 1 - pad, sh - 1 - pad],
            radius=r,
            fill=hex_to_rgba(fill_hex, 255),
            outline=stroke_col,
            width=max(1, int(round(self._ui.scale * 1.0 * SS * 0.6))) if self._border else 0,
        )
        self._photo = _pil_to_tk(img, w, h)
        self.delete("bg_img")
        self.create_image(0, 0, anchor="nw", image=self._photo, tags="bg_img")
        self.tag_lower("bg_img")

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        self._outer_bg = outer_bg or theme["surface"]
        self._redraw()


# ---------------------------------------------------------------------------
# M3BadgePill — Tiny crisp tonal pill badge
# ---------------------------------------------------------------------------

class M3BadgePill(tk.Canvas):
    """Crisp 2x supersampled tonal pill badge."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        theme: Dict[str, str],
        ui: UIScale,
        bg_role: str = "primary_container",
        fg_role: str = "on_primary_container",
        outer_bg: Optional[str] = None,
        font_px: float = 10,
        weight: str = "Bold",
        pad_x: float = 9,
        height_dp: float = 22,
    ) -> None:
        self._text = text
        self._theme = theme
        self._ui = ui
        self._bg_role = bg_role
        self._fg_role = fg_role
        self._outer_bg = outer_bg or theme["surface_container"]
        self._font_px = font_px
        self._weight = weight
        self._pad_x = pad_x
        self._height_dp = height_dp
        self._photo: Optional[ImageTk.PhotoImage] = None
        super().__init__(parent, bg=self._outer_bg, highlightthickness=0, bd=0, height=ui.dp(height_dp))
        self._redraw()

    def set_text(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _redraw(self) -> None:
        th = self._theme
        ui = self._ui
        f_ss = get_pil_font(ui.dpf(self._font_px) * SS, weight=self._weight)
        tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        bb = tmp.textbbox((0, 0), self._text, font=f_ss)
        tw = (bb[2] - bb[0]) / SS
        w = max(ui.dp(24), int(math.ceil(tw + ui.dp(self._pad_x) * 2)))
        h = ui.dp(self._height_dp)
        self.configure(width=w, height=h, bg=self._outer_bg)

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle(
            [1, 1, sw - 2, sh - 2],
            radius=sh / 2.0,
            fill=hex_to_rgba(th[self._bg_role], 255),
        )
        d.text((sw / 2.0, sh / 2.0), self._text, font=f_ss, fill=hex_to_rgba(th[self._fg_role]), anchor="mm")
        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


# ---------------------------------------------------------------------------
# M3StatusPill — Header live status pill with colored dot
# ---------------------------------------------------------------------------

class M3StatusPill(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        theme: Dict[str, str],
        ui: UIScale,
        outer_bg: Optional[str] = None,
    ) -> None:
        self._text = text
        self._dot_mode = "muted"  # ok | warn | crit | muted | primary
        self._theme = theme
        self._ui = ui
        self._outer_bg = outer_bg or theme["surface"]
        self._photo: Optional[ImageTk.PhotoImage] = None
        super().__init__(parent, bg=self._outer_bg, highlightthickness=0, bd=0, height=ui.dp(30))
        self._redraw()

    def set_status(self, text: str, dot_mode: str = "muted") -> None:
        self._text = text
        self._dot_mode = dot_mode
        self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _dot_color(self) -> str:
        th = self._theme
        return {
            "ok": th["ok"],
            "warn": th["warn"],
            "crit": th["crit"],
            "primary": th["primary"],
        }.get(self._dot_mode, th["outline"])

    def _redraw(self) -> None:
        th = self._theme
        ui = self._ui
        disp = self._text if len(self._text) <= 34 else self._text[:33] + "…"
        f_ss = get_pil_font(ui.dpf(11.5) * SS, weight="Medium")
        tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        bb = tmp.textbbox((0, 0), disp, font=f_ss)
        tw = (bb[2] - bb[0]) / SS
        w = max(ui.dp(92), int(math.ceil(tw + ui.dp(36))))
        h = ui.dp(30)
        self.configure(width=w, height=h, bg=self._outer_bg)

        dot_hex = self._dot_color()
        bg_hex = blend_hex(th["surface_container_high"], dot_hex, 0.14 if self._dot_mode != "muted" else 0.0)
        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle(
            [1, 1, sw - 2, sh - 2],
            radius=sh / 2.0,
            fill=hex_to_rgba(bg_hex, 255),
            outline=hex_to_rgba(th["outline_variant"], 140),
            width=1,
        )
        dr = ui.dpf(4.2) * SS
        dx = ui.dpf(14) * SS
        cy = sh / 2.0
        # Soft halo
        d.ellipse([dx - dr * 1.7, cy - dr * 1.7, dx + dr * 1.7, cy + dr * 1.7], fill=hex_to_rgba(dot_hex, 65))
        d.ellipse([dx - dr, cy - dr, dx + dr, cy + dr], fill=hex_to_rgba(dot_hex, 255))
        d.text(
            (dx + dr + ui.dpf(8) * SS, cy),
            disp,
            font=f_ss,
            fill=hex_to_rgba(th["on_surface"]),
            anchor="lm",
        )
        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


# ---------------------------------------------------------------------------
# M3Button — Shape-morphing expressive button with optional icon
# ---------------------------------------------------------------------------

class M3Button(tk.Canvas):
    """Material 3 Expressive button (filled / tonal / outlined / danger / text)."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], None],
        theme: Dict[str, str],
        ui: UIScale,
        kind: str = "filled",
        icon: Optional[str] = None,
        height_dp: float = 42,
        font_px: float = 13,
        weight: str = "SemiBold",
        radius_dp: Optional[float] = None,
        outer_bg: Optional[str] = None,
        expand_width: bool = False,
        min_width_dp: float = 0,
    ) -> None:
        self._text = text
        self._command = command
        self._theme = theme
        self._ui = ui
        self._kind = kind
        self._icon = icon
        self._height_dp = height_dp
        self._font_px = font_px
        self._weight = weight
        self._radius_dp = radius_dp
        self._outer_bg = outer_bg or theme["surface_container"]
        self._expand = expand_width
        self._min_width_dp = min_width_dp
        self._hover = False
        self._pressed = False
        self._photo: Optional[ImageTk.PhotoImage] = None

        init_w = self._measure_width()
        super().__init__(
            parent,
            bg=self._outer_bg,
            highlightthickness=0,
            bd=0,
            width=init_w,
            height=ui.dp(height_dp),
            cursor="hand2",
        )
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", lambda e: self._redraw())
        self._redraw()

    def _measure_width(self) -> int:
        ui = self._ui
        f_ss = get_pil_font(ui.dpf(self._font_px) * SS, weight=self._weight)
        tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
        bb = tmp.textbbox((0, 0), self._text, font=f_ss)
        tw = (bb[2] - bb[0]) / SS
        icon_extra = ui.dp(22) if self._icon else 0
        w = int(math.ceil(tw + icon_extra + ui.dp(36)))
        return max(ui.dp(self._min_width_dp), w)

    def configure_state(
        self,
        text: Optional[str] = None,
        kind: Optional[str] = None,
        icon: Optional[str] = None,
        radius_dp: Optional[float] = -1,
    ) -> None:
        if text is not None:
            self._text = text
        if kind is not None:
            self._kind = kind
        if icon is not None:
            self._icon = icon
        if radius_dp != -1:
            self._radius_dp = radius_dp
        if not self._expand:
            self.configure(width=self._measure_width())
        self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _colors(self) -> Tuple[str, str, Optional[str]]:
        th = self._theme
        if self._kind == "filled":
            bg, fg, brd = th["primary"], th["on_primary"], None
        elif self._kind == "tonal":
            bg, fg, brd = th["primary_container"], th["on_primary_container"], None
        elif self._kind == "danger":
            bg, fg, brd = th["error_container"], th["on_error_container"], th["error"]
        elif self._kind == "outlined":
            bg, fg, brd = self._outer_bg, th["on_surface"], th["outline_variant"]
        else:  # text
            bg, fg, brd = self._outer_bg, th["primary"], None

        if self._pressed:
            bg = blend_hex(bg, fg, 0.16)
        elif self._hover:
            bg = blend_hex(bg, fg, 0.10)
        return bg, fg, brd

    def _on_enter(self, _e=None) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _e=None) -> None:
        self._hover = False
        self._pressed = False
        self._redraw()

    def _on_press(self, _e=None) -> None:
        self._pressed = True
        self._redraw()

    def _on_release(self, e=None) -> None:
        was = self._pressed
        self._pressed = False
        self._redraw()
        if was and e is not None and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self._command()

    def _redraw(self) -> None:
        w = max(self._ui.dp(32), self.winfo_width() if self.winfo_width() > 4 else int(self.cget("width")))
        h = self._ui.dp(self._height_dp)
        self.configure(bg=self._outer_bg)
        bg, fg, brd = self._colors()

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)

        rad = (sh / 2.0) if self._radius_dp is None else min(sh / 2.0, self._ui.dpf(self._radius_dp) * SS)
        if self._pressed:
            rad = max(self._ui.dpf(10) * SS, rad * 0.72)

        d.rounded_rectangle(
            [1, 1, sw - 2, sh - 2],
            radius=rad,
            fill=hex_to_rgba(bg, 255),
            outline=hex_to_rgba(brd, 190) if brd else None,
            width=max(1, int(round(SS * 0.9))) if brd else 0,
        )

        f_ss = get_pil_font(self._ui.dpf(self._font_px) * SS, weight=self._weight)
        bb = d.textbbox((0, 0), self._text, font=f_ss)
        tw = bb[2] - bb[0]
        if self._icon:
            isz = self._ui.dpf(15) * SS
            gap = self._ui.dpf(8) * SS
            tot = isz + gap + tw
            x0 = (sw - tot) / 2.0
            draw_icon(d, self._icon, x0 + isz / 2.0, sh / 2.0, isz, hex_to_rgba(fg), stroke=self._ui.dpf(2.0) * SS)
            d.text((x0 + isz + gap + tw / 2.0, sh / 2.0), self._text, font=f_ss, fill=hex_to_rgba(fg), anchor="mm")
        else:
            d.text((sw / 2.0, sh / 2.0), self._text, font=f_ss, fill=hex_to_rgba(fg), anchor="mm")

        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


# ---------------------------------------------------------------------------
# M3IconButton — Circular or squircle icon button
# ---------------------------------------------------------------------------

class M3IconButton(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        icon: str,
        command: Callable[[], None],
        theme: Dict[str, str],
        ui: UIScale,
        size_dp: float = 38,
        kind: str = "tonal",  # tonal | ghost | danger_ghost | filled
        radius_dp: Optional[float] = None,
        outer_bg: Optional[str] = None,
        icon_dp: float = 16,
    ) -> None:
        self._icon = icon
        self._command = command
        self._theme = theme
        self._ui = ui
        self._size_dp = size_dp
        self._kind = kind
        self._radius_dp = radius_dp
        self._outer_bg = outer_bg or theme["surface"]
        self._icon_dp = icon_dp
        self._hover = False
        self._pressed = False
        self._photo: Optional[ImageTk.PhotoImage] = None

        sz = ui.dp(size_dp)
        super().__init__(
            parent,
            bg=self._outer_bg,
            highlightthickness=0,
            bd=0,
            width=sz,
            height=sz,
            cursor="hand2",
        )
        self.bind("<Enter>", lambda e: self._set_state(hover=True))
        self.bind("<Leave>", lambda e: self._set_state(hover=False, pressed=False))
        self.bind("<ButtonPress-1>", lambda e: self._set_state(pressed=True))
        self.bind("<ButtonRelease-1>", self._on_release)
        self._redraw()

    def _set_state(self, hover: Optional[bool] = None, pressed: Optional[bool] = None) -> None:
        if hover is not None:
            self._hover = hover
        if pressed is not None:
            self._pressed = pressed
        self._redraw()

    def _on_release(self, e) -> None:
        was = self._pressed
        self._pressed = False
        self._redraw()
        if was and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self._command()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _redraw(self) -> None:
        th = self._theme
        sz = self._ui.dp(self._size_dp)
        self.configure(bg=self._outer_bg, width=sz, height=sz)
        s = sz * SS

        if self._kind == "filled":
            bg, fg = th["primary"], th["on_primary"]
        elif self._kind == "tonal":
            bg, fg = th["surface_container_high"], th["on_surface"]
        elif self._kind == "danger_ghost":
            bg = th["error_container"] if (self._hover or self._pressed) else self._outer_bg
            fg = th["on_error_container"] if (self._hover or self._pressed) else th["on_surface_variant"]
        else:  # ghost
            bg = th["surface_container_high"] if (self._hover or self._pressed) else self._outer_bg
            fg = th["on_surface"] if (self._hover or self._pressed) else th["on_surface_variant"]

        if self._pressed and self._kind not in ("danger_ghost", "ghost"):
            bg = blend_hex(bg, fg, 0.16)
        elif self._hover and self._kind not in ("danger_ghost", "ghost"):
            bg = blend_hex(bg, fg, 0.09)

        img = Image.new("RGBA", (s, s), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)
        rad = (s / 2.0) if self._radius_dp is None else min(s / 2.0, self._ui.dpf(self._radius_dp) * SS)
        if bg != self._outer_bg:
            d.rounded_rectangle([1, 1, s - 2, s - 2], radius=rad, fill=hex_to_rgba(bg, 255))
        draw_icon(
            d, self._icon, s / 2.0, s / 2.0,
            self._ui.dpf(self._icon_dp) * SS,
            hex_to_rgba(fg),
            stroke=self._ui.dpf(1.9) * SS,
        )
        self._photo = _pil_to_tk(img, sz, sz)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


# ---------------------------------------------------------------------------
# M3ThemeSwatchBar — 5 vibrant live theme dots for the top bar
# ---------------------------------------------------------------------------

class M3ThemeSwatchBar(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        active_key: str,
        on_select: Callable[[str], None],
        theme: Dict[str, str],
        ui: UIScale,
        outer_bg: Optional[str] = None,
    ) -> None:
        self._active = active_key
        self._hover_idx = -1
        self._on_select = on_select
        self._theme = theme
        self._ui = ui
        self._outer_bg = outer_bg or theme["surface"]
        self._photo: Optional[ImageTk.PhotoImage] = None

        self._step = ui.dp(26)
        w = len(THEME_ORDER) * self._step + ui.dp(6)
        h = ui.dp(30)
        super().__init__(parent, bg=self._outer_bg, highlightthickness=0, bd=0, width=w, height=h, cursor="hand2")
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda e: self._set_hover(-1))
        self.bind("<ButtonRelease-1>", self._on_click)
        self._redraw()

    def _hit(self, x: int) -> int:
        idx = int((x - self._ui.dp(3)) // self._step)
        return idx if 0 <= idx < len(THEME_ORDER) else -1

    def _on_motion(self, e) -> None:
        self._set_hover(self._hit(e.x))

    def _set_hover(self, idx: int) -> None:
        if idx != self._hover_idx:
            self._hover_idx = idx
            self._redraw()

    def _on_click(self, e) -> None:
        idx = self._hit(e.x)
        if 0 <= idx < len(THEME_ORDER):
            key = THEME_ORDER[idx]
            self._active = key
            self._redraw()
            self._on_select(key)

    def set_active(self, key: str) -> None:
        if key != self._active:
            self._active = key
            self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _redraw(self) -> None:
        ui = self._ui
        th = self._theme
        w = len(THEME_ORDER) * self._step + ui.dp(6)
        h = ui.dp(30)
        self.configure(bg=self._outer_bg, width=w, height=h)

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)
        cy = sh / 2.0
        for i, key in enumerate(THEME_ORDER):
            cx = (ui.dp(3) + self._step * (i + 0.5)) * SS
            sw_col = THEMES[key]["swatch"]
            is_act = key == self._active
            is_hov = i == self._hover_idx
            r_dot = (ui.dpf(8.0) if is_act else (ui.dpf(7.5) if is_hov else ui.dpf(6.8))) * SS
            if is_act:
                ro = ui.dpf(11.2) * SS
                d.ellipse(
                    [cx - ro, cy - ro, cx + ro, cy + ro],
                    outline=hex_to_rgba(th["on_surface"], 230),
                    width=max(2, int(ui.dpf(1.8) * SS)),
                )
            elif is_hov:
                ro = ui.dpf(10.6) * SS
                d.ellipse([cx - ro, cy - ro, cx + ro, cy + ro], fill=hex_to_rgba(th["surface_container_highest"], 220))
            d.ellipse([cx - r_dot, cy - r_dot, cx + r_dot, cy + r_dot], fill=hex_to_rgba(sw_col, 255))

        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


# ---------------------------------------------------------------------------
# M3SegmentedBar — Expressive connected button group
# ---------------------------------------------------------------------------

class M3SegmentedBar(tk.Canvas):
    """M3 Expressive connected segmented button group with outer-pill / inner-6dp corners."""

    def __init__(
        self,
        parent: tk.Misc,
        items: Sequence[Tuple[str, str, Optional[str]]],  # (key, label, icon_name)
        active_key: str,
        on_select: Callable[[str], None],
        theme: Dict[str, str],
        ui: UIScale,
        height_dp: float = 40,
        font_px: float = 12,
        emphasis: str = "tonal",  # tonal | primary
        outer_bg: Optional[str] = None,
    ) -> None:
        self._items = list(items)
        self._active = active_key
        self._hover_idx = -1
        self._on_select = on_select
        self._theme = theme
        self._ui = ui
        self._height_dp = height_dp
        self._font_px = font_px
        self._emphasis = emphasis
        self._outer_bg = outer_bg or theme["surface_container"]
        self._photo: Optional[ImageTk.PhotoImage] = None
        self._rects: List[Tuple[int, int]] = []

        super().__init__(
            parent,
            bg=self._outer_bg,
            highlightthickness=0,
            bd=0,
            height=ui.dp(height_dp),
            cursor="hand2",
        )
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda e: self._set_hover(-1))
        self.bind("<ButtonRelease-1>", self._on_click)

    def _hit(self, x: int) -> int:
        for i, (x0, x1) in enumerate(self._rects):
            if x0 <= x <= x1:
                return i
        return -1

    def _on_motion(self, e) -> None:
        self._set_hover(self._hit(e.x))

    def _set_hover(self, idx: int) -> None:
        if idx != self._hover_idx:
            self._hover_idx = idx
            self._redraw()

    def _on_click(self, e) -> None:
        idx = self._hit(e.x)
        if 0 <= idx < len(self._items):
            key = self._items[idx][0]
            self._active = key
            self._redraw()
            self._on_select(key)

    def set_active(self, key: str) -> None:
        self._active = key
        self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _redraw(self) -> None:
        w = self.winfo_width()
        h = self._ui.dp(self._height_dp)
        if w < 24:
            return
        th = self._theme
        ui = self._ui
        self.configure(bg=self._outer_bg, height=h)

        n = max(1, len(self._items))
        gap = ui.dpf(3.0)
        seg_w = (w - gap * (n - 1)) / n
        self._rects = []

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)

        r_out = sh / 2.0
        r_in = ui.dpf(6.5) * SS
        f_act = get_pil_font(ui.dpf(self._font_px) * SS, weight="SemiBold")
        f_off = get_pil_font(ui.dpf(self._font_px) * SS, weight="Medium")

        for i, (key, label, icon_name) in enumerate(self._items):
            lx0 = i * (seg_w + gap)
            lx1 = lx0 + seg_w
            self._rects.append((int(lx0), int(lx1)))
            x0, x1 = lx0 * SS + 1, lx1 * SS - 1
            y0, y1 = 1, sh - 2

            is_act = key == self._active
            is_hov = i == self._hover_idx

            if is_act:
                bg = th["primary"] if self._emphasis == "primary" else th["primary_container"]
                fg = th["on_primary"] if self._emphasis == "primary" else th["on_primary_container"]
                radii = (r_out, r_out, r_out, r_out)
                f_use = f_act
            else:
                base_bg = th["surface_container_high"] if self._emphasis == "tonal" else th["surface_container"]
                bg = blend_hex(base_bg, th["on_surface"], 0.08) if is_hov else base_bg
                fg = th["on_surface"] if is_hov else th["on_surface_variant"]
                tl = r_out if i == 0 else r_in
                bl = r_out if i == 0 else r_in
                tr = r_out if i == n - 1 else r_in
                br = r_out if i == n - 1 else r_in
                radii = (tl, tr, br, bl)
                f_use = f_off

            _rrect_corners(d, x0, y0, x1, y1, radii, fill=hex_to_rgba(bg, 255))

            # Draw icon + text centered
            bb = d.textbbox((0, 0), label, font=f_use)
            tw = bb[2] - bb[0]
            cx = (x0 + x1) / 2.0
            cy = (y0 + y1) / 2.0
            if icon_name:
                isz = ui.dpf(14) * SS
                igap = ui.dpf(6) * SS
                tot = isz + igap + tw
                sx = cx - tot / 2.0
                draw_icon(d, icon_name, sx + isz / 2.0, cy, isz, hex_to_rgba(fg), stroke=ui.dpf(1.85) * SS)
                d.text((sx + isz + igap + tw / 2.0, cy), label, font=f_use, fill=hex_to_rgba(fg), anchor="mm")
            else:
                d.text((cx, cy), label, font=f_use, fill=hex_to_rgba(fg), anchor="mm")

        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


# ---------------------------------------------------------------------------
# M3MetricChip — Shape-morphing expressive metric tile for 3x3 matrix
# ---------------------------------------------------------------------------

class M3MetricChip(tk.Canvas):
    """Selectable metric card that morphs from 18dp pill to 13dp squircle when active."""

    def __init__(
        self,
        parent: tk.Misc,
        key: str,
        title: str,
        subtitle: str,
        var: tk.BooleanVar,
        command: Callable[[], None],
        theme: Dict[str, str],
        ui: UIScale,
        height_dp: float = 64,
        outer_bg: Optional[str] = None,
    ) -> None:
        self.key = key
        self._title = title
        self._subtitle = subtitle
        self._var = var
        self._command = command
        self._theme = theme
        self._ui = ui
        self._height_dp = height_dp
        self._outer_bg = outer_bg or theme["surface_container"]
        self._live_value = "—"
        self._hover = False
        self._photo: Optional[ImageTk.PhotoImage] = None

        super().__init__(
            parent,
            bg=self._outer_bg,
            highlightthickness=0,
            bd=0,
            height=ui.dp(height_dp),
            cursor="hand2",
        )
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._on_click)

    def _set_hover(self, hov: bool) -> None:
        if hov != self._hover:
            self._hover = hov
            self._redraw()

    def _on_click(self, e) -> None:
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self._var.set(not self._var.get())
            self._redraw()
            self._command()

    def set_live_value(self, text: str) -> None:
        if text != self._live_value:
            self._live_value = text
            self._redraw()

    def refresh(self) -> None:
        self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _redraw(self) -> None:
        w = self.winfo_width()
        h = self._ui.dp(self._height_dp)
        if w < 20:
            return
        th = self._theme
        ui = self._ui
        on = bool(self._var.get())
        self.configure(bg=self._outer_bg, height=h)

        if on:
            bg = blend_hex(th["primary_container"], th["on_primary_container"], 0.06 if self._hover else 0.0)
            brd = th["primary"]
            fg = th["on_primary_container"]
            sub_fg = blend_hex(th["on_primary_container"], th["primary_container"], 0.25)
            rad = ui.dpf(13) * SS
        else:
            bg = blend_hex(th["surface_container_high"], th["on_surface"], 0.07 if self._hover else 0.0)
            brd = th["outline_variant"]
            fg = th["on_surface"]
            sub_fg = th["on_surface_variant"]
            rad = ui.dpf(18) * SS

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle(
            [1, 1, sw - 2, sh - 2],
            radius=rad,
            fill=hex_to_rgba(bg, 255),
            outline=hex_to_rgba(brd, 200 if on else 140),
            width=max(1, int(round(SS * (1.2 if on else 0.8)))),
        )

        pad_x = ui.dpf(11) * SS
        # Top row: Title + check badge on right
        f_title = get_pil_font(ui.dpf(12.2) * SS, weight="Bold")
        d.text((pad_x, ui.dpf(17) * SS), self._title, font=f_title, fill=hex_to_rgba(fg), anchor="lm")

        badge_r = ui.dpf(8.2) * SS
        bx = sw - pad_x - badge_r
        by = ui.dpf(17) * SS
        if on:
            d.ellipse([bx - badge_r, by - badge_r, bx + badge_r, by + badge_r], fill=hex_to_rgba(th["primary"], 255))
            draw_icon(d, "check", bx, by, ui.dpf(10.5) * SS, hex_to_rgba(th["on_primary"]), stroke=ui.dpf(1.9) * SS)
        else:
            d.ellipse(
                [bx - badge_r, by - badge_r, bx + badge_r, by + badge_r],
                outline=hex_to_rgba(th["outline"], 170),
                width=max(1, int(round(SS * 0.9))),
            )

        # Middle: subtitle
        f_sub = get_pil_font(ui.dpf(9.6) * SS, weight="Regular", condensed=len(self._subtitle) > 10)
        d.text((pad_x, ui.dpf(33) * SS), self._subtitle, font=f_sub, fill=hex_to_rgba(sub_fg), anchor="lm")

        # Bottom: live readout
        val_col = th["primary"] if on else th["on_surface_variant"]
        f_val = get_pil_font(ui.dpf(10.5) * SS, weight="SemiBold")
        d.text((pad_x, sh - ui.dpf(14) * SS), self._live_value, font=f_val, fill=hex_to_rgba(val_col), anchor="lm")

        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


# ---------------------------------------------------------------------------
# M3Switch — Authentic Material 3 52x32 toggle switch with checkmark thumb
# ---------------------------------------------------------------------------

class M3Switch(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        var: tk.BooleanVar,
        on_change: Callable[[], None],
        theme: Dict[str, str],
        ui: UIScale,
        outer_bg: Optional[str] = None,
    ) -> None:
        self._var = var
        self._on_change = on_change
        self._theme = theme
        self._ui = ui
        self._outer_bg = outer_bg or theme["surface_container"]
        self._hover = False
        self._photo: Optional[ImageTk.PhotoImage] = None

        w, h = ui.dp(52), ui.dp(30)
        super().__init__(parent, bg=self._outer_bg, highlightthickness=0, bd=0, width=w, height=h, cursor="hand2")
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._toggle)
        self._redraw()

    def _set_hover(self, hov: bool) -> None:
        if hov != self._hover:
            self._hover = hov
            self._redraw()

    def _toggle(self, _e=None) -> None:
        self._var.set(not self._var.get())
        self._redraw()
        self._on_change()

    def refresh(self) -> None:
        self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _redraw(self) -> None:
        ui = self._ui
        th = self._theme
        w, h = ui.dp(52), ui.dp(30)
        self.configure(bg=self._outer_bg, width=w, height=h)
        on = bool(self._var.get())

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)

        if on:
            track = blend_hex(th["primary"], "#FFFFFF", 0.08) if self._hover else th["primary"]
            d.rounded_rectangle([1, 1, sw - 2, sh - 2], radius=sh / 2.0, fill=hex_to_rgba(track, 255))
            tr = ui.dpf(11.0) * SS
            tx = sw - ui.dpf(15.0) * SS
            ty = sh / 2.0
            d.ellipse([tx - tr, ty - tr, tx + tr, ty + tr], fill=hex_to_rgba(th["on_primary"], 255))
            draw_icon(d, "check", tx, ty, ui.dpf(11.5) * SS, hex_to_rgba(th["primary"]), stroke=ui.dpf(2.0) * SS)
        else:
            track = th["surface_container_highest"]
            d.rounded_rectangle(
                [1, 1, sw - 2, sh - 2],
                radius=sh / 2.0,
                fill=hex_to_rgba(track, 255),
                outline=hex_to_rgba(th["outline"], 230),
                width=max(2, int(round(ui.dpf(1.8) * SS))),
            )
            tr = ui.dpf(8.5 if self._hover else 7.4) * SS
            tx = ui.dpf(15.0) * SS
            ty = sh / 2.0
            d.ellipse([tx - tr, ty - tr, tx + tr, ty + tr], fill=hex_to_rgba(th["outline"], 255))

        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


# ---------------------------------------------------------------------------
# M3Stepper — Expressive pill stepper with optional quick-preset chips
# ---------------------------------------------------------------------------

class M3Stepper(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        var: tk.DoubleVar,
        lo: float,
        hi: float,
        step: float,
        fmt: str,
        command: Callable[[], None],
        theme: Dict[str, str],
        ui: UIScale,
        width_dp: float = 152,
        height_dp: float = 36,
        outer_bg: Optional[str] = None,
    ) -> None:
        self._var = var
        self._lo = float(lo)
        self._hi = float(hi)
        self._step = float(step)
        self._fmt = fmt
        self._command = command
        self._theme = theme
        self._ui = ui
        self._width_dp = width_dp
        self._height_dp = height_dp
        self._outer_bg = outer_bg or theme["surface_container"]
        self._hover: Optional[str] = None  # "minus" | "plus" | None
        self._photo: Optional[ImageTk.PhotoImage] = None

        super().__init__(
            parent,
            bg=self._outer_bg,
            highlightthickness=0,
            bd=0,
            width=ui.dp(width_dp),
            height=ui.dp(height_dp),
            cursor="hand2",
        )
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda e: self._set_hover(None))
        self.bind("<ButtonRelease-1>", self._on_click)
        self._redraw()

    def _zone(self, x: int) -> Optional[str]:
        w = self._ui.dp(self._width_dp)
        btn_w = self._ui.dp(self._height_dp)
        if 0 <= x <= btn_w:
            return "minus"
        if w - btn_w <= x <= w:
            return "plus"
        return None

    def _on_motion(self, e) -> None:
        self._set_hover(self._zone(e.x))

    def _set_hover(self, z: Optional[str]) -> None:
        if z != self._hover:
            self._hover = z
            self._redraw()

    def _on_click(self, e) -> None:
        z = self._zone(e.x)
        if z == "minus":
            self._bump(-1)
        elif z == "plus":
            self._bump(1)

    def _bump(self, direction: int) -> None:
        try:
            v = float(self._var.get())
        except Exception:
            v = self._lo
        nv = max(self._lo, min(self._hi, round((v + direction * self._step) * 100.0) / 100.0))
        self._var.set(nv)
        self._redraw()
        self._command()

    def refresh(self) -> None:
        self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _redraw(self) -> None:
        ui = self._ui
        th = self._theme
        w = ui.dp(self._width_dp)
        h = ui.dp(self._height_dp)
        self.configure(bg=self._outer_bg, width=w, height=h)

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle(
            [1, 1, sw - 2, sh - 2],
            radius=sh / 2.0,
            fill=hex_to_rgba(th["surface_container_lowest"], 255),
            outline=hex_to_rgba(th["outline_variant"], 165),
            width=1,
        )

        bs = sh - 8
        # Minus button
        mx0, my0, mx1, my1 = 4, 4, 4 + bs, sh - 4
        m_bg = th["primary_container"] if self._hover == "minus" else th["surface_container_high"]
        m_fg = th["on_primary_container"] if self._hover == "minus" else th["on_surface"]
        d.ellipse([mx0, my0, mx1, my1], fill=hex_to_rgba(m_bg, 255))
        draw_icon(d, "minus", (mx0 + mx1) / 2, sh / 2, ui.dpf(12) * SS, hex_to_rgba(m_fg), stroke=ui.dpf(2.0) * SS)

        # Plus button
        px0, py0, px1, py1 = sw - 4 - bs, 4, sw - 4, sh - 4
        p_bg = th["primary_container"] if self._hover == "plus" else th["surface_container_high"]
        p_fg = th["on_primary_container"] if self._hover == "plus" else th["on_surface"]
        d.ellipse([px0, py0, px1, py1], fill=hex_to_rgba(p_bg, 255))
        draw_icon(d, "plus", (px0 + px1) / 2, sh / 2, ui.dpf(12) * SS, hex_to_rgba(p_fg), stroke=ui.dpf(2.0) * SS)

        # Value label
        try:
            txt = self._fmt.format(float(self._var.get()))
        except Exception:
            txt = "—"
        f_val = get_pil_font(ui.dpf(12.5) * SS, weight="Bold")
        d.text((sw / 2.0, sh / 2.0), txt, font=f_val, fill=hex_to_rgba(th["on_surface"]), anchor="mm")

        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


# ---------------------------------------------------------------------------
# M3KpiTile — Recessed mini telemetry card with expressive progress bar
# ---------------------------------------------------------------------------

class M3KpiTile(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        label: str,
        theme: Dict[str, str],
        ui: UIScale,
        height_dp: float = 64,
        outer_bg: Optional[str] = None,
    ) -> None:
        self._label = label
        self._value = "—"
        self._pct: Optional[float] = None
        self._theme = theme
        self._ui = ui
        self._height_dp = height_dp
        self._outer_bg = outer_bg or theme["surface_container"]
        self._photo: Optional[ImageTk.PhotoImage] = None

        super().__init__(parent, bg=self._outer_bg, highlightthickness=0, bd=0, height=ui.dp(height_dp))
        self.bind("<Configure>", lambda e: self._redraw())

    def set_data(self, value: str, pct: Optional[float] = None) -> None:
        if value != self._value or pct != self._pct:
            self._value = value
            self._pct = pct
            self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _redraw(self) -> None:
        w = self.winfo_width()
        h = self._ui.dp(self._height_dp)
        if w < 30:
            return
        th = self._theme
        ui = self._ui
        self.configure(bg=self._outer_bg, height=h)

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle(
            [1, 1, sw - 2, sh - 2],
            radius=ui.dpf(15) * SS,
            fill=hex_to_rgba(th["surface_container_lowest"], 255),
            outline=hex_to_rgba(th["outline_variant"], 120),
            width=1,
        )

        pad_x = ui.dpf(11) * SS
        pct_val = self._pct
        if pct_val is None:
            accent = th["outline"]
        elif pct_val > 85:
            accent = th["crit"]
        elif pct_val >= 65:
            accent = th["warn"]
        else:
            accent = th["primary"]

        # Label left, % badge right
        f_lbl = get_pil_font(ui.dpf(10.2) * SS, weight="SemiBold")
        d.text((pad_x, ui.dpf(15) * SS), self._label, font=f_lbl, fill=hex_to_rgba(th["on_surface_variant"]), anchor="lm")

        if pct_val is not None:
            ptxt = f"{pct_val:.0f}%"
            f_p = get_pil_font(ui.dpf(9.5) * SS, weight="Bold")
            pbb = d.textbbox((0, 0), ptxt, font=f_p)
            pw = (pbb[2] - pbb[0]) + ui.dpf(10) * SS
            ph = ui.dpf(16) * SS
            px1 = sw - pad_x
            px0 = px1 - pw
            py = ui.dpf(15) * SS
            pbg = blend_hex(th["surface_container_high"], accent, 0.25)
            d.rounded_rectangle([px0, py - ph / 2, px1, py + ph / 2], radius=ph / 2, fill=hex_to_rgba(pbg, 255))
            d.text(((px0 + px1) / 2, py), ptxt, font=f_p, fill=hex_to_rgba(accent), anchor="mm")

        # Main value
        f_val = get_pil_font(ui.dpf(13.5) * SS, weight="ExtraBold", condensed=len(self._value) > 10)
        d.text((pad_x, ui.dpf(36) * SS), self._value, font=f_val, fill=hex_to_rgba(th["on_surface"]), anchor="lm")

        # Mini M3 Expressive bar
        by0 = sh - ui.dpf(13) * SS
        by1 = sh - ui.dpf(8.5) * SS
        bx0 = pad_x
        bx1 = sw - pad_x
        r = (by1 - by0) / 2.0
        d.rounded_rectangle([bx0, by0, bx1, by1], radius=r, fill=hex_to_rgba(th["surface_container_highest"], 255))
        if pct_val is not None and pct_val > 0.5:
            frac = max(0.0, min(1.0, pct_val / 100.0))
            aw = max(by1 - by0, (bx1 - bx0) * frac)
            d.rounded_rectangle([bx0, by0, bx0 + aw, by1], radius=r, fill=hex_to_rgba(accent, 255))
        if pct_val is None or pct_val < 95.0:
            dr = ui.dpf(1.5) * SS
            dcx = bx1 - r
            dcy = (by0 + by1) / 2.0
            d.ellipse([dcx - dr, dcy - dr, dcx + dr, dcy + dr], fill=hex_to_rgba(accent, 180))

        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


# ---------------------------------------------------------------------------
# M3Sparkline — 2x supersampled dual-series telemetry area chart
# ---------------------------------------------------------------------------

class M3Sparkline(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        theme: Dict[str, str],
        ui: UIScale,
        height_dp: float = 82,
        outer_bg: Optional[str] = None,
    ) -> None:
        self._theme = theme
        self._ui = ui
        self._height_dp = height_dp
        self._outer_bg = outer_bg or theme["surface_container"]
        self._s1: List[float] = []  # CPU
        self._s2: List[float] = []  # RAM
        self._label1 = "CPU"
        self._label2 = "RAM"
        self._photo: Optional[ImageTk.PhotoImage] = None

        super().__init__(parent, bg=self._outer_bg, highlightthickness=0, bd=0, height=ui.dp(height_dp))
        self.bind("<Configure>", lambda e: self._redraw())

    def push_sample(self, cpu_pct: float, ram_pct: float) -> None:
        self._s1.append(max(0.0, min(100.0, float(cpu_pct))))
        self._s2.append(max(0.0, min(100.0, float(ram_pct))))
        if len(self._s1) > 40:
            self._s1 = self._s1[-40:]
        if len(self._s2) > 40:
            self._s2 = self._s2[-40:]
        self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _redraw(self) -> None:
        w = self.winfo_width()
        h = self._ui.dp(self._height_dp)
        if w < 40:
            return
        th = self._theme
        ui = self._ui
        self.configure(bg=self._outer_bg, height=h)

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        overlay = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        od = ImageDraw.Draw(overlay)

        d.rounded_rectangle(
            [1, 1, sw - 2, sh - 2],
            radius=ui.dpf(15) * SS,
            fill=hex_to_rgba(th["surface_container_lowest"], 255),
            outline=hex_to_rgba(th["outline_variant"], 120),
            width=1,
        )

        # Header legend
        pad_x = ui.dpf(12) * SS
        top_y = ui.dpf(14) * SS
        f_leg = get_pil_font(ui.dpf(9.5) * SS, weight="SemiBold")
        d.text((pad_x, top_y), "ІСТОРІЯ НАВАНТАЖЕННЯ", font=f_leg, fill=hex_to_rgba(th["on_surface_variant"]), anchor="lm")

        c1 = th["primary"]
        c2 = th["tertiary"]
        # Right legend dots
        lx = sw - pad_x
        v2 = f"{self._s2[-1]:.0f}%" if self._s2 else "—"
        t2 = f"{self._label2} {v2}"
        bb2 = d.textbbox((0, 0), t2, font=f_leg)
        tw2 = bb2[2] - bb2[0]
        d.text((lx, top_y), t2, font=f_leg, fill=hex_to_rgba(c2), anchor="rm")
        dr = ui.dpf(3.0) * SS
        d.ellipse([lx - tw2 - ui.dpf(11) * SS, top_y - dr, lx - tw2 - ui.dpf(5) * SS, top_y + dr], fill=hex_to_rgba(c2))

        lx2 = lx - tw2 - ui.dpf(20) * SS
        v1 = f"{self._s1[-1]:.0f}%" if self._s1 else "—"
        t1 = f"{self._label1} {v1}"
        bb1 = d.textbbox((0, 0), t1, font=f_leg)
        tw1 = bb1[2] - bb1[0]
        d.text((lx2, top_y), t1, font=f_leg, fill=hex_to_rgba(c1), anchor="rm")
        d.ellipse([lx2 - tw1 - ui.dpf(11) * SS, top_y - dr, lx2 - tw1 - ui.dpf(5) * SS, top_y + dr], fill=hex_to_rgba(c1))

        # Plot region
        gx0 = pad_x
        gx1 = sw - pad_x
        gy0 = ui.dpf(28) * SS
        gy1 = sh - ui.dpf(10) * SS
        gw = gx1 - gx0
        gh = gy1 - gy0

        # Subtle dashed 50% & 100% grid lines
        for frac in (0.0, 0.5, 1.0):
            yy = gy0 + gh * frac
            step_x = ui.dpf(8) * SS
            cx = gx0
            while cx < gx1:
                d.line([(cx, yy), (min(gx1, cx + step_x * 0.5), yy)], fill=hex_to_rgba(th["outline_variant"], 90), width=1)
                cx += step_x

        def draw_series(vals: List[float], color: str, fill_alpha: int) -> None:
            if len(vals) < 2:
                return
            pts = []
            max_n = 39
            offset = max(0, max_n - (len(vals) - 1))
            for idx, v in enumerate(vals):
                px = gx0 + gw * ((offset + idx) / max_n)
                py = gy1 - gh * (v / 100.0)
                pts.append((px, py))
            poly = [(pts[0][0], gy1)] + pts + [(pts[-1][0], gy1)]
            r, g, b = hex_to_rgb(color)
            od.polygon(poly, fill=(r, g, b, fill_alpha))
            od.line(pts, fill=(r, g, b, 240), width=max(2, int(round(ui.dpf(1.8) * SS))), joint="curve")
            ex, ey = pts[-1]
            er = ui.dpf(3.0) * SS
            od.ellipse([ex - er, ey - er, ex + er, ey + er], fill=(r, g, b, 255))

        draw_series(self._s2, c2, 42)
        draw_series(self._s1, c1, 56)

        img = Image.alpha_composite(img, overlay)
        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


# ---------------------------------------------------------------------------
# M3TextField — Rounded container wrapping a crisp native tk.Entry
# ---------------------------------------------------------------------------

class M3TextField(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        var: tk.StringVar,
        theme: Dict[str, str],
        ui: UIScale,
        placeholder: str = "",
        on_submit: Optional[Callable[[], None]] = None,
        height_dp: float = 40,
        outer_bg: Optional[str] = None,
    ) -> None:
        self._var = var
        self._theme = theme
        self._ui = ui
        self._placeholder = placeholder
        self._on_submit = on_submit
        self._height_dp = height_dp
        self._outer_bg = outer_bg or theme["surface_container"]
        self._focused = False
        self._photo: Optional[ImageTk.PhotoImage] = None

        super().__init__(parent, bg=self._outer_bg, highlightthickness=0, bd=0, height=ui.dp(height_dp))
        self.entry = tk.Entry(
            self,
            textvariable=var,
            bg=theme["surface_container_lowest"],
            fg=theme["on_surface"],
            insertbackground=theme["primary"],
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=(UI_FONT, -ui.dp(12)),
        )
        self._win_id = self.create_window(ui.dp(14), ui.dp(height_dp) // 2, anchor="w", window=self.entry)
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        if on_submit:
            self.entry.bind("<Return>", lambda e: on_submit())
        self.bind("<Configure>", self._on_configure)

    def _on_focus_in(self, _e=None) -> None:
        self._focused = True
        self._redraw()

    def _on_focus_out(self, _e=None) -> None:
        self._focused = False
        self._redraw()
        if self._on_submit:
            self._on_submit()

    def _on_configure(self, event) -> None:
        w = max(20, event.width - self._ui.dp(28))
        self.itemconfigure(self._win_id, width=w)
        self.coords(self._win_id, self._ui.dp(14), self._ui.dp(self._height_dp) // 2)
        self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self.entry.configure(
            bg=theme["surface_container_lowest"],
            fg=theme["on_surface"],
            insertbackground=theme["primary"],
        )
        self._redraw()

    def _redraw(self) -> None:
        w = self.winfo_width()
        h = self._ui.dp(self._height_dp)
        if w < 24:
            return
        th = self._theme
        self.configure(bg=self._outer_bg, height=h)
        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)
        brd = th["primary"] if self._focused else th["outline_variant"]
        bw = int(round(SS * (1.5 if self._focused else 0.9)))
        d.rounded_rectangle(
            [1, 1, sw - 2, sh - 2],
            radius=self._ui.dpf(14) * SS,
            fill=hex_to_rgba(th["surface_container_lowest"], 255),
            outline=hex_to_rgba(brd, 240 if self._focused else 170),
            width=max(1, bw),
        )
        self._photo = _pil_to_tk(img, w, h)
        self.delete("bg")
        self.create_image(0, 0, anchor="nw", image=self._photo, tags="bg")
        self.tag_lower("bg")


# ---------------------------------------------------------------------------
# M3ThemeCardRow — Larger 5-theme selector cards for the Device settings tab
# ---------------------------------------------------------------------------

class M3ThemeCardRow(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        active_key: str,
        on_select: Callable[[str], None],
        theme: Dict[str, str],
        ui: UIScale,
        height_dp: float = 54,
        outer_bg: Optional[str] = None,
    ) -> None:
        self._active = active_key
        self._hover_idx = -1
        self._on_select = on_select
        self._theme = theme
        self._ui = ui
        self._height_dp = height_dp
        self._outer_bg = outer_bg or theme["surface_container"]
        self._rects: List[Tuple[int, int]] = []
        self._photo: Optional[ImageTk.PhotoImage] = None

        super().__init__(parent, bg=self._outer_bg, highlightthickness=0, bd=0, height=ui.dp(height_dp), cursor="hand2")
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Motion>", lambda e: self._set_hover(self._hit(e.x)))
        self.bind("<Leave>", lambda e: self._set_hover(-1))
        self.bind("<ButtonRelease-1>", self._on_click)

    def _hit(self, x: int) -> int:
        for i, (x0, x1) in enumerate(self._rects):
            if x0 <= x <= x1:
                return i
        return -1

    def _set_hover(self, idx: int) -> None:
        if idx != self._hover_idx:
            self._hover_idx = idx
            self._redraw()

    def _on_click(self, e) -> None:
        idx = self._hit(e.x)
        if 0 <= idx < len(THEME_ORDER):
            key = THEME_ORDER[idx]
            self._active = key
            self._redraw()
            self._on_select(key)

    def set_active(self, key: str) -> None:
        if key != self._active:
            self._active = key
            self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _redraw(self) -> None:
        w = self.winfo_width()
        h = self._ui.dp(self._height_dp)
        if w < 40:
            return
        th = self._theme
        ui = self._ui
        self.configure(bg=self._outer_bg, height=h)

        n = len(THEME_ORDER)
        gap = ui.dpf(7)
        cw = (w - gap * (n - 1)) / n
        self._rects = []

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)
        f_name = get_pil_font(ui.dpf(10.5) * SS, weight="SemiBold")

        for i, key in enumerate(THEME_ORDER):
            lx0 = i * (cw + gap)
            lx1 = lx0 + cw
            self._rects.append((int(lx0), int(lx1)))
            x0, x1 = lx0 * SS + 1, lx1 * SS - 1
            y0, y1 = 1, sh - 2

            is_act = key == self._active
            is_hov = i == self._hover_idx
            spec = THEMES[key]

            if is_act:
                bg = th["primary_container"]
                brd = th["primary"]
                fg = th["on_primary_container"]
                rad = ui.dpf(14) * SS
            else:
                bg = blend_hex(th["surface_container_high"], th["on_surface"], 0.08 if is_hov else 0.0)
                brd = th["outline_variant"]
                fg = th["on_surface"]
                rad = ui.dpf(18) * SS

            d.rounded_rectangle(
                [x0, y0, x1, y1],
                radius=rad,
                fill=hex_to_rgba(bg, 255),
                outline=hex_to_rgba(brd, 230 if is_act else 130),
                width=max(1, int(round(SS * (1.3 if is_act else 0.8)))),
            )
            cx = (x0 + x1) / 2.0
            r_dot = ui.dpf(8.5) * SS
            dy = y0 + ui.dpf(20) * SS
            d.ellipse([cx - r_dot, dy - r_dot, cx + r_dot, dy + r_dot], fill=hex_to_rgba(spec["swatch"], 255))
            if is_act:
                draw_icon(d, "check", cx, dy, ui.dpf(10.5) * SS, hex_to_rgba(spec["on_primary"]), stroke=ui.dpf(1.9) * SS)
            d.text((cx, y1 - ui.dpf(13) * SS), spec["name"], font=f_name, fill=hex_to_rgba(fg), anchor="mm")

        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


# ---------------------------------------------------------------------------
# M3MiniChips — Compact quick-value chip row (e.g. 0.5с | 1с | 2с | 5с)
# ---------------------------------------------------------------------------

class M3MiniChips(tk.Canvas):
    def __init__(
        self,
        parent: tk.Misc,
        values: Sequence[Tuple[float, str]],
        active_val: float,
        on_select: Callable[[float], None],
        theme: Dict[str, str],
        ui: UIScale,
        height_dp: float = 28,
        outer_bg: Optional[str] = None,
    ) -> None:
        self._values = list(values)
        self._active = float(active_val)
        self._hover_idx = -1
        self._on_select = on_select
        self._theme = theme
        self._ui = ui
        self._height_dp = height_dp
        self._outer_bg = outer_bg or theme["surface_container"]
        self._rects: List[Tuple[int, int]] = []
        self._photo: Optional[ImageTk.PhotoImage] = None

        w = self._calc_width()
        super().__init__(parent, bg=self._outer_bg, highlightthickness=0, bd=0, width=w, height=ui.dp(height_dp), cursor="hand2")
        self.bind("<Motion>", lambda e: self._set_hover(self._hit(e.x)))
        self.bind("<Leave>", lambda e: self._set_hover(-1))
        self.bind("<ButtonRelease-1>", self._on_click)
        self._redraw()

    def _calc_width(self) -> int:
        return len(self._values) * self._ui.dp(44) + max(0, len(self._values) - 1) * self._ui.dp(5)

    def _hit(self, x: int) -> int:
        for i, (x0, x1) in enumerate(self._rects):
            if x0 <= x <= x1:
                return i
        return -1

    def _set_hover(self, idx: int) -> None:
        if idx != self._hover_idx:
            self._hover_idx = idx
            self._redraw()

    def _on_click(self, e) -> None:
        idx = self._hit(e.x)
        if 0 <= idx < len(self._values):
            val = float(self._values[idx][0])
            self._active = val
            self._redraw()
            self._on_select(val)

    def set_active(self, val: float) -> None:
        self._active = float(val)
        self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _redraw(self) -> None:
        ui = self._ui
        th = self._theme
        w = self._calc_width()
        h = ui.dp(self._height_dp)
        self.configure(bg=self._outer_bg, width=w, height=h)
        gap = ui.dp(5)
        cw = ui.dp(44)
        self._rects = []

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)
        f = get_pil_font(ui.dpf(10.5) * SS, weight="SemiBold")

        for i, (val, label) in enumerate(self._values):
            lx0 = i * (cw + gap)
            lx1 = lx0 + cw
            self._rects.append((lx0, lx1))
            is_act = abs(float(val) - self._active) < 0.05
            is_hov = i == self._hover_idx
            if is_act:
                bg, fg = th["primary_container"], th["on_primary_container"]
            else:
                bg = blend_hex(th["surface_container_high"], th["on_surface"], 0.08 if is_hov else 0.0)
                fg = th["on_surface_variant"]
            d.rounded_rectangle([lx0 * SS + 1, 1, lx1 * SS - 1, sh - 2], radius=sh / 2.0, fill=hex_to_rgba(bg, 255))
            d.text(((lx0 + lx1) * SS / 2.0, sh / 2.0), label, font=f, fill=hex_to_rgba(fg), anchor="mm")

        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)


class M3Slider(tk.Canvas):
    """Material 3 Expressive thick-track slider with vertical pill handle and leading icon."""

    def __init__(
        self,
        parent: tk.Misc,
        value: float = 100,
        min_val: float = 0,
        max_val: float = 100,
        step: float = 1,
        on_change: Optional[Callable[[int], None]] = None,
        on_commit: Optional[Callable[[int], None]] = None,
        theme: Optional[Dict[str, str]] = None,
        ui: Optional[UIScale] = None,
        height_dp: float = 28,
        icon: Optional[str] = None,
        outer_bg: Optional[str] = None,
    ) -> None:
        self._theme = theme or {}
        self._ui = ui or UIScale(1.0)
        self._min = float(min_val)
        self._max = float(max_val)
        self._step = max(1e-6, float(step))
        self._value = self._clamp(value)
        self._on_change = on_change
        self._on_commit = on_commit
        self._height_dp = height_dp
        self._icon = icon
        self._outer_bg = outer_bg or self._theme.get("surface_container", "#1E1E24")
        self._hover = False
        self._dragging = False
        self._width = self._ui.dp(180)
        self._photo: Optional[ImageTk.PhotoImage] = None

        h = self._ui.dp(height_dp)
        super().__init__(
            parent,
            bg=self._outer_bg,
            highlightthickness=0,
            bd=0,
            width=self._width,
            height=h,
            cursor="hand2",
        )
        self.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<MouseWheel>", self._on_wheel)
        self._redraw()

    def _clamp(self, val: float) -> int:
        v = max(self._min, min(self._max, float(val)))
        snapped = round((v - self._min) / self._step) * self._step + self._min
        return int(round(max(self._min, min(self._max, snapped))))

    def _track_bounds(self) -> Tuple[float, float]:
        ui = self._ui
        left = float(ui.dp(24)) if self._icon else float(ui.dp(4))
        right = max(left + ui.dp(24), float(self._width - ui.dp(4)))
        return left, right

    def _val_from_x(self, x: float) -> int:
        x0, x1 = self._track_bounds()
        frac = (x - x0) / max(1.0, x1 - x0)
        frac = max(0.0, min(1.0, frac))
        return self._clamp(self._min + frac * (self._max - self._min))

    def _on_configure(self, e) -> None:
        if e.width > 8 and e.width != self._width:
            self._width = e.width
            self._redraw()

    def _on_enter(self, _e) -> None:
        self._hover = True
        self._redraw()

    def _on_leave(self, _e) -> None:
        self._hover = False
        if not self._dragging:
            self._redraw()

    def _on_press(self, e) -> None:
        self._dragging = True
        val = self._val_from_x(e.x)
        changed = val != self._value
        self._value = val
        self._redraw()
        if changed and self._on_change:
            self._on_change(val)

    def _on_drag(self, e) -> None:
        if not self._dragging:
            return
        val = self._val_from_x(e.x)
        if val != self._value:
            self._value = val
            self._redraw()
            if self._on_change:
                self._on_change(val)

    def _on_release(self, e) -> None:
        if not self._dragging:
            return
        self._dragging = False
        val = self._val_from_x(e.x)
        self._value = val
        self._redraw()
        if self._on_commit:
            self._on_commit(val)

    def _on_wheel(self, e) -> None:
        delta = 5 if e.delta > 0 else -5
        val = self._clamp(self._value + delta)
        if val != self._value:
            self._value = val
            self._redraw()
            if self._on_change:
                self._on_change(val)
            if self._on_commit:
                self._on_commit(val)

    def set_value(self, val: float) -> None:
        nv = self._clamp(val)
        if nv != self._value:
            self._value = nv
            self._redraw()

    def apply_theme(self, theme: Dict[str, str], outer_bg: Optional[str] = None) -> None:
        self._theme = theme
        if outer_bg is not None:
            self._outer_bg = outer_bg
        self._redraw()

    def _redraw(self) -> None:
        ui = self._ui
        th = self._theme
        w = max(ui.dp(60), self._width)
        h = ui.dp(self._height_dp)
        self.configure(bg=self._outer_bg, height=h)

        sw, sh = w * SS, h * SS
        img = Image.new("RGBA", (sw, sh), hex_to_rgba(self._outer_bg, 255))
        d = ImageDraw.Draw(img)

        cy = sh / 2.0
        if self._icon:
            ic_col = th["primary"] if (self._dragging or self._hover) else th["on_surface_variant"]
            draw_icon(d, self._icon, ui.dpf(9.5) * SS, cy, ui.dpf(15.5) * SS, hex_to_rgba(ic_col, 255), stroke=1.8 * SS)

        x0_1x, x1_1x = self._track_bounds()
        tx0 = x0_1x * SS
        tx1 = x1_1x * SS
        track_h = ui.dpf(12) * SS
        ty0 = cy - track_h / 2.0
        ty1 = cy + track_h / 2.0
        tr = track_h / 2.0

        frac = (self._value - self._min) / max(1e-6, self._max - self._min)
        frac = max(0.0, min(1.0, frac))
        hx = tx0 + frac * (tx1 - tx0)

        gap = ui.dpf(4) * SS
        handle_w = ui.dpf(5 if (self._hover or self._dragging) else 4) * SS
        handle_h = ui.dpf(min(self._height_dp - 4, 24)) * SS
        hh_half = handle_h / 2.0
        hw_half = handle_w / 2.0

        active_col = th["primary"]
        if self._dragging:
            active_col = blend_hex(active_col, "#FFFFFF", 0.14)
        inactive_col = th["surface_container_highest"]
        if self._hover and not self._dragging:
            inactive_col = blend_hex(inactive_col, th["on_surface"], 0.06)

        # Active left track
        ax1 = hx - hw_half - gap
        if ax1 > tx0 + 2:
            r_right = ui.dpf(2.5) * SS
            _rrect_corners(
                d, tx0, ty0, ax1, ty1,
                radii=(tr, r_right, r_right, tr),
                fill=hex_to_rgba(active_col, 255),
            )

        # Inactive right track
        ix0 = hx + hw_half + gap
        if tx1 > ix0 + 2:
            r_left = ui.dpf(2.5) * SS
            _rrect_corners(
                d, ix0, ty0, tx1, ty1,
                radii=(r_left, tr, tr, r_left),
                fill=hex_to_rgba(inactive_col, 255),
            )

        # Stop dot at the end of inactive track
        if self._value < self._max:
            dr = ui.dpf(2.2) * SS
            dx = tx1 - tr
            if dx > ix0 + dr:
                d.ellipse([dx - dr, cy - dr, dx + dr, cy + dr], fill=hex_to_rgba(th["primary"], 180))

        # Vertical pill handle
        d.rounded_rectangle(
            [hx - hw_half, cy - hh_half, hx + hw_half, cy + hh_half],
            radius=hw_half,
            fill=hex_to_rgba(active_col, 255),
        )

        self._photo = _pil_to_tk(img, w, h)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)
