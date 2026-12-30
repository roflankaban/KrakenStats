"""
Kraken Stats — Professional Material 3 Expressive Studio for NZXT Kraken Z (320x320 LCD).

Запуск:
    python kraken_z_stats_app.py [--minimized]
    KrakenStats.exe [--minimized]

Налаштування: %APPDATA%\\KrakenStats\\settings.json
"""

from __future__ import annotations

import gc
import os
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageTk

from engine import (
    APP_DIR,
    APP_NAME,
    DEFAULTS,
    METRICS,
    MODES,
    ORIENTATIONS,
    PRESETS,
    PREVIEW_PATH,
    SETTINGS_FILE,
    NVMLHelper,
    AppResourceTracker,
    StatsEngine,
    build_blocks_and_lines,
    collect_pc_metrics,
    is_playwright_available,
    load_settings,
    save_settings,
    set_start_with_windows,
)
from lcd_renderer import (
    _icon_master,
    make_icon_image,
    render_carousel_lcd,
    render_clock_lcd,
    render_metrics_lcd,
    render_web_placeholder_lcd,
)
import m3_theme
from m3_theme import (
    DEFAULT_THEME_KEY,
    blend_hex,
    get_theme,
    hex_to_rgb,
    hex_to_rgba,
    register_ui_font,
)
from m3_widgets import (
    M3BadgePill,
    M3Button,
    M3Card,
    M3IconButton,
    M3KpiTile,
    M3MetricChip,
    M3MiniChips,
    M3SegmentedBar,
    M3Slider,
    M3Sparkline,
    M3StatusPill,
    M3Stepper,
    M3Switch,
    M3TextField,
    M3ThemeCardRow,
    M3ThemeSwatchBar,
    UIScale,
)

_mutex_handle = None
_SS = 2


def _set_dpi_aware() -> None:
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _single_instance() -> bool:
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        global _mutex_handle
        _mutex_handle = kernel32.CreateMutexW(None, False, "Local\\KrakenStatsSingleInstance")
        return kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return True


_SHOW_EVENT_NAME = "Local\\KrakenStatsShowEvent"


def _top_hwnd(root: tk.Misc) -> int:
    import ctypes

    wid = root.winfo_id()
    return int(ctypes.windll.user32.GetParent(wid) or wid)


def _trim_working_set() -> None:
    """Release unused Python/Tk working-set memory pages when hidden to system tray."""
    gc.collect()
    if sys.platform == "win32":
        try:
            import ctypes

            k32 = ctypes.windll.kernel32
            k32.SetProcessWorkingSetSize(k32.GetCurrentProcess(), -1, -1)
        except Exception:
            pass


def _enable_taskbar_icon(root: tk.Misc) -> None:
    """Show frameless overrideredirect(True) window in Windows Taskbar and Alt-Tab."""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = _top_hwnd(root)
        GWL_EXSTYLE = -20
        WS_EX_APPWINDOW = 0x00040000
        WS_EX_TOOLWINDOW = 0x00000080
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOZORDER = 0x0004
        SWP_FRAMECHANGED = 0x0020

        get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        style = int(get_long(hwnd, GWL_EXSTYLE))
        new_style = (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        if new_style != style:
            set_long(hwnd, GWL_EXSTYLE, new_style)
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED)
    except Exception:
        pass


def _bring_to_front(root: tk.Misc) -> None:
    """Reliably raise and focus a frameless Tk window above all other Windows apps, without staying pinned."""
    try:
        root.deiconify()
        root.attributes("-topmost", True)
        root.lift()
        root.update_idletasks()
    except Exception:
        pass

    try:
        import ctypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = _top_hwnd(root)
        SW_SHOW = 5
        HWND_TOPMOST = -1
        HWND_NOTOPMOST = -2
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_SHOWWINDOW = 0x0040

        user32.ShowWindow(hwnd, SW_SHOW)
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
        user32.BringWindowToTop(hwnd)

        fg_hwnd = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        cur_tid = kernel32.GetCurrentThreadId()
        attached = False
        try:
            if fg_tid and fg_tid != cur_tid:
                attached = bool(user32.AttachThreadInput(fg_tid, cur_tid, True))
            user32.SetForegroundWindow(hwnd)
            user32.SetFocus(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(fg_tid, cur_tid, False)

        user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
    except Exception:
        pass

    try:
        root.focus_force()
        root.after(150, lambda: root.attributes("-topmost", False))
    except Exception:
        pass


def _signal_existing_instance() -> bool:
    """Signal the already-running KrakenStats instance to bring its window to the front."""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        EVENT_MODIFY_STATE = 0x0002
        h = kernel32.OpenEventW(EVENT_MODIFY_STATE, False, _SHOW_EVENT_NAME)
        if not h:
            return False
        try:
            return bool(kernel32.SetEvent(h))
        finally:
            kernel32.CloseHandle(h)
    except Exception:
        return False


def _apply_win11_rounded_corners(root: tk.Misc) -> None:
    try:
        import ctypes

        hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        val = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd,
            33,  # DWMWA_WINDOW_CORNER_PREFERENCE
            ctypes.byref(val),
            ctypes.sizeof(val),
        )
    except Exception:
        pass


def _make_ico_file(theme: Optional[Dict[str, str]] = None) -> Optional[str]:
    ico = os.path.join(tempfile.gettempdir(), "kraken_stats.ico")
    try:
        _icon_master(theme).save(
            ico,
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
        return ico
    except Exception:
        return None


def _show_already_running_dialog() -> None:
    theme = get_theme(load_settings().get("theme", DEFAULT_THEME_KEY))
    r = tk.Tk()
    ui = UIScale.from_root(r)
    r.overrideredirect(True)
    r.configure(bg=theme["outline_variant"])
    r.attributes("-alpha", 0.0)

    outer = tk.Frame(r, bg=theme["surface"], bd=0, highlightthickness=0)
    outer.pack(fill="both", expand=True, padx=1, pady=1)

    card = M3Card(outer, theme, ui, radius=24, pad_x=24, pad_y=20, role="surface_container", outer_bg=theme["surface"])
    card.pack(fill="both", expand=True, padx=ui.dp(10), pady=ui.dp(10))

    tk.Label(
        card.body,
        text=APP_NAME,
        bg=theme["surface_container"],
        fg=theme["primary"],
        font=(m3_theme.UI_FONT, -ui.dp(15), "bold"),
    ).pack(pady=(0, ui.dp(6)))

    tk.Label(
        card.body,
        text="Програма вже запущена — перевір системний трей,\nабо натисни «Показати» в її меню.",
        bg=theme["surface_container"],
        fg=theme["on_surface_variant"],
        font=(m3_theme.UI_FONT, -ui.dp(11)),
        justify="center",
    ).pack(pady=(0, ui.dp(14)))

    btn = M3Button(
        card.body,
        text="Зрозуміло",
        command=r.destroy,
        theme=theme,
        ui=ui,
        kind="filled",
        height_dp=38,
        font_px=12,
        outer_bg=theme["surface_container"],
        min_width_dp=120,
    )
    btn.pack()

    r.update_idletasks()
    w = max(ui.dp(360), r.winfo_reqwidth())
    h = max(ui.dp(186), r.winfo_reqheight())
    sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
    r.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")
    _apply_win11_rounded_corners(r)
    _enable_taskbar_icon(r)
    r.attributes("-alpha", 1.0)
    _bring_to_front(r)
    if "--minimized" in sys.argv:
        r.after(4000, r.destroy)
    r.mainloop()


# ---------------------------------------------------------------------------
# Main Application Studio
# ---------------------------------------------------------------------------

class App:
    def __init__(self, settings: Dict[str, Any], auto_close_after: Optional[int] = None) -> None:
        self.settings = settings
        self.theme = get_theme(settings.get("theme", DEFAULT_THEME_KEY))
        self.nvml = NVMLHelper()
        self.engine: Optional[StatsEngine] = None
        self.tray = None

        self._drag_origin = (0, 0)
        self._preview_mtime = 0.0
        self._preview_photo: Optional[ImageTk.PhotoImage] = None
        self._bezel_cache_key: Optional[Tuple[int, str]] = None
        self._bezel_base: Optional[Image.Image] = None
        self._bezel_mask: Optional[Image.Image] = None
        self._bezel_inner_px = 0
        self._bezel_offset = 0
        self._pending_preview_lock = threading.Lock()
        self._pending_preview: Optional[Image.Image] = None
        self._preview_drain_scheduled = False
        self._app_icon_photo: Optional[ImageTk.PhotoImage] = None
        self._local_slide_idx = 0
        self._last_vals: Dict[str, Tuple[float, str]] = {}
        self._device_name = "Не підключено"
        self._kraken_connected = False
        self._active_tab = "display"
        self._polling_busy = False
        self._closing = False
        self._restore_override_needed = False
        self._last_bri_push_ts = 0.0
        self._pv_dp = 188
        self._res_tracker = AppResourceTracker()
        self._last_res: Dict[str, Any] = {}
        self._ui_visible = True
        self._has_engine_preview = False

        # Track themed tk widgets for instant hot-swapping
        self._bg_frames: List[Tuple[tk.Widget, str]] = []
        self._labels: List[Tuple[tk.Label, str, str]] = []  # (label, bg_role, fg_role)
        self._cards: List[Tuple[M3Card, str]] = []  # (card, outer_role)
        self._themed_widgets: List[Tuple[Any, str]] = []  # (widget, outer_role)

        # Build root window
        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.overrideredirect(True)
        self.root.attributes("-alpha", 0.0)
        self.ui = UIScale.from_root(self.root)

        ico_path = _make_ico_file(self.theme)
        if ico_path:
            try:
                self.root.iconbitmap(ico_path)
            except Exception:
                pass

        # Window dimensions clamped cleanly to screen work area
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        win_w = min(sw - 40, self.ui.dp(964))
        win_h = min(sh - 48, self.ui.dp(714))
        pos_x = max(0, (sw - win_w) // 2)
        pos_y = max(0, (sh - win_h) // 2)
        self.root.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        self.root.configure(bg=self.theme["outline_variant"])
        self.root.bind("<Map>", self._on_map)
        self.root.bind("<Unmap>", self._on_unmap)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # Tk variables
        self.var_interval = tk.DoubleVar(value=float(settings.get("interval", 2.0)))
        self.var_slide_time = tk.DoubleVar(value=float(settings.get("slide_time", 3.0)))
        self.var_url = tk.StringVar(value=str(settings.get("url", "")))
        self.var_autostart = tk.BooleanVar(value=bool(settings.get("start_with_windows", False)))
        self.var_tray = tk.BooleanVar(value=bool(settings.get("minimize_to_tray", True)))
        self.metric_vars: Dict[str, tk.BooleanVar] = {
            k: tk.BooleanVar(value=(k in settings.get("visible", DEFAULTS["visible"])))
            for k in METRICS
        }

        # Outer 1px border frame
        self.shell = tk.Frame(self.root, bg=self.theme["surface"], bd=0, highlightthickness=0)
        self.shell.pack(fill="both", expand=True, padx=1, pady=1)
        self._bg_frames.append((self.shell, "surface"))

        self._build_topbar()
        self._build_body()

        self.root.update_idletasks()
        _apply_win11_rounded_corners(self.root)
        _enable_taskbar_icon(self.root)
        self.root.attributes("-alpha", 1.0)

        # Create named wake event so a second launch raises this window instead of spawning a dialog
        self._show_event = None
        try:
            import ctypes

            self._show_event = ctypes.windll.kernel32.CreateEventW(None, False, False, _SHOW_EVENT_NAME)
        except Exception:
            self._show_event = None

        # Initial telemetry & preview draw
        self._poll_local_telemetry()
        self._poll_app_resources()
        self._render_local_preview()
        self._update_preset_highlight()
        self._update_diag_labels()

        # Start preview file watcher & single-instance wake poll
        self.root.after(1200, self._preview_tick)
        if self._show_event:
            self.root.after(400, self._check_wake_event)

        if auto_close_after:
            self.root.after(auto_close_after, self.quit)

    def _is_ui_visible(self) -> bool:
        return bool(self._ui_visible and not self._closing)

    def _check_wake_event(self) -> None:
        if self._closing or not self._show_event:
            return
        try:
            import ctypes

            if ctypes.windll.kernel32.WaitForSingleObject(self._show_event, 0) == 0:
                self._show()
        except Exception:
            pass
        self.root.after(400, self._check_wake_event)

    # ------------------------------------------------------------------
    # Theme registration helpers
    # ------------------------------------------------------------------

    def _reg_frame(self, w: tk.Widget, role: str = "surface") -> tk.Widget:
        self._bg_frames.append((w, role))
        return w

    def _reg_label(self, parent: tk.Misc, text: str, font_px: float, weight: str = "normal",
                   bg_role: str = "surface_container", fg_role: str = "on_surface", **kw) -> tk.Label:
        font_tuple = (m3_theme.UI_FONT, -self.ui.dp(font_px), weight) if weight != "normal" else (m3_theme.UI_FONT, -self.ui.dp(font_px))
        lbl = tk.Label(parent, text=text, bg=self.theme[bg_role], fg=self.theme[fg_role], font=font_tuple, **kw)
        self._labels.append((lbl, bg_role, fg_role))
        return lbl

    def _reg_card(self, parent: tk.Misc, outer_role: str = "surface", **kw) -> M3Card:
        card = M3Card(parent, self.theme, self.ui, outer_bg=self.theme[outer_role], **kw)
        self._cards.append((card, outer_role))
        return card

    def _reg_widget(self, w: Any, outer_role: str = "surface_container") -> Any:
        self._themed_widgets.append((w, outer_role))
        return w

    # ------------------------------------------------------------------
    # Top App Bar
    # ------------------------------------------------------------------

    def _build_topbar(self) -> None:
        ui = self.ui
        bar = tk.Frame(self.shell, bg=self.theme["surface_container_low"], height=ui.dp(56), bd=0, highlightthickness=0)
        bar.pack(fill="x", side="top")
        bar.pack_propagate(False)
        self._reg_frame(bar, "surface_container_low")

        # Hairline bottom divider
        div = tk.Frame(self.shell, bg=self.theme["outline_variant"], height=1, bd=0, highlightthickness=0)
        div.pack(fill="x", side="top")
        self._reg_frame(div, "outline_variant")

        # Left brand cluster
        left = tk.Frame(bar, bg=self.theme["surface_container_low"], bd=0)
        left.pack(side="left", padx=(ui.dp(18), 0), pady=ui.dp(10))
        self._reg_frame(left, "surface_container_low")

        self.icon_label = tk.Label(left, bg=self.theme["surface_container_low"], bd=0)
        self.icon_label.pack(side="left", padx=(0, ui.dp(10)))
        self._labels.append((self.icon_label, "surface_container_low", "on_surface"))
        self._refresh_header_icon()

        brand_title = self._reg_label(
            left, APP_NAME, font_px=15, weight="bold",
            bg_role="surface_container_low", fg_role="on_surface",
        )
        brand_title.pack(side="left", padx=(0, ui.dp(8)))

        self.series_badge = self._reg_widget(
            M3BadgePill(
                left, "Z-SERIES", self.theme, ui,
                bg_role="primary_container", fg_role="on_primary_container",
                outer_bg=self.theme["surface_container_low"],
                font_px=9.2, pad_x=8, height_dp=20,
            ),
            "surface_container_low",
        )
        self.series_badge.pack(side="left", pady=(ui.dp(1), 0))

        # Right controls cluster
        right = tk.Frame(bar, bg=self.theme["surface_container_low"], bd=0)
        right.pack(side="right", padx=(0, ui.dp(12)))
        self._reg_frame(right, "surface_container_low")

        self.btn_close = self._reg_widget(
            M3IconButton(
                right, "close", self._on_close, self.theme, ui,
                size_dp=32, kind="danger_ghost", icon_dp=13,
                outer_bg=self.theme["surface_container_low"],
            ),
            "surface_container_low",
        )
        self.btn_close.pack(side="right", padx=(ui.dp(4), 0))

        self.btn_min = self._reg_widget(
            M3IconButton(
                right, "minimize", self._minimize, self.theme, ui,
                size_dp=32, kind="ghost", icon_dp=13,
                outer_bg=self.theme["surface_container_low"],
            ),
            "surface_container_low",
        )
        self.btn_min.pack(side="right", padx=(ui.dp(2), 0))

        vdiv = tk.Frame(right, bg=self.theme["outline_variant"], width=1, height=ui.dp(20), bd=0)
        vdiv.pack(side="right", padx=ui.dp(10))
        self._reg_frame(vdiv, "outline_variant")

        self.swatch_bar = self._reg_widget(
            M3ThemeSwatchBar(
                right,
                active_key=self.settings.get("theme", DEFAULT_THEME_KEY),
                on_select=self._set_theme,
                theme=self.theme,
                ui=ui,
                outer_bg=self.theme["surface_container_low"],
            ),
            "surface_container_low",
        )
        self.swatch_bar.pack(side="right")

        # Center-right status pill
        self.status_pill = self._reg_widget(
            M3StatusPill(
                bar, "Зупинено", self.theme, ui,
                outer_bg=self.theme["surface_container_low"],
            ),
            "surface_container_low",
        )
        self.status_pill.pack(side="right", padx=(0, ui.dp(16)))

        # Draggable header binding
        for widget in (bar, left, brand_title, self.icon_label):
            widget.bind("<Button-1>", self._drag_start)
            widget.bind("<B1-Motion>", self._drag_move)

    def _refresh_header_icon(self) -> None:
        sz = self.ui.dp(28)
        pil_ico = make_icon_image(self.theme).resize((sz, sz), Image.LANCZOS)
        self._app_icon_photo = ImageTk.PhotoImage(pil_ico)
        self.icon_label.configure(image=self._app_icon_photo)

    # ------------------------------------------------------------------
    # Main Asymmetric Two-Column Studio Body
    # ------------------------------------------------------------------

    def _build_body(self) -> None:
        ui = self.ui
        body = tk.Frame(self.shell, bg=self.theme["surface"], bd=0, highlightthickness=0)
        body.pack(fill="both", expand=True, padx=ui.dp(16), pady=ui.dp(14))
        self._reg_frame(body, "surface")

        body.columnconfigure(0, weight=0, minsize=ui.dp(336))
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        # Left column — Hero LCD Stage + Telemetry
        left_col = tk.Frame(body, bg=self.theme["surface"], width=ui.dp(336), bd=0)
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, ui.dp(14)))
        left_col.grid_propagate(False)
        self._reg_frame(left_col, "surface")
        self._build_left_column(left_col)

        # Right column — Expressive Studio Config Tabs
        right_col = tk.Frame(body, bg=self.theme["surface"], bd=0)
        right_col.grid(row=0, column=1, sticky="nsew")
        self._reg_frame(right_col, "surface")
        self._build_right_column(right_col)

    def _build_left_column(self, parent: tk.Frame) -> None:
        ui = self.ui

        # ── Card 1: Hero LCD Stage ──
        stage_card = self._reg_card(
            parent, outer_role="surface", radius=26, pad_x=16, pad_y=12,
            role="surface_container", border=True,
        )
        stage_card.pack(fill="x", pady=(0, ui.dp(10)))
        sb = stage_card.body

        # Stage header
        hdr = tk.Frame(sb, bg=self.theme["surface_container"], bd=0)
        hdr.pack(fill="x", pady=(0, ui.dp(10)))
        self._reg_frame(hdr, "surface_container")

        self._reg_label(
            hdr, "ЕКРАН KRAKEN Z", font_px=10.2, weight="bold",
            bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(side="left")

        self.ori_badge = self._reg_widget(
            M3BadgePill(
                hdr, f"{int(self.settings.get('orientation', 0))}°", self.theme, ui,
                bg_role="surface_container_highest", fg_role="on_surface",
                outer_bg=self.theme["surface_container"],
                font_px=9.5, pad_x=8, height_dp=20,
            ),
            "surface_container",
        )
        self.ori_badge.pack(side="right", padx=(ui.dp(6), 0))

        self.mode_badge = self._reg_widget(
            M3BadgePill(
                hdr, MODES.get(self.settings.get("mode", "metrics"), "Метрики"), self.theme, ui,
                bg_role="secondary_container", fg_role="on_secondary_container",
                outer_bg=self.theme["surface_container"],
                font_px=9.5, pad_x=9, height_dp=20,
            ),
            "surface_container",
        )
        self.mode_badge.pack(side="right")

        # Circular 188x188 LCD preview inside hardware bezel ring
        pv_size = ui.dp(self._pv_dp)
        self.preview_canvas = tk.Canvas(
            sb, width=pv_size, height=pv_size,
            bg=self.theme["surface_container"], highlightthickness=0, bd=0,
        )
        self.preview_canvas.pack(pady=(ui.dp(1), ui.dp(6)))

        # Quick LCD brightness row (always accessible on every tab)
        bri_val = int(self.settings.get("brightness", DEFAULTS["brightness"]))
        bri_row = tk.Frame(sb, bg=self.theme["surface_container"], bd=0)
        bri_row.pack(fill="x", pady=(0, ui.dp(8)))
        self._reg_frame(bri_row, "surface_container")
        self.bri_slider_stage = self._reg_widget(
            M3Slider(
                bri_row,
                value=bri_val,
                min_val=0,
                max_val=100,
                step=1,
                on_change=self._on_brightness_live,
                on_commit=self._on_brightness_commit,
                theme=self.theme,
                ui=ui,
                height_dp=26,
                icon="brightness",
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.bri_slider_stage.pack(side="left", fill="x", expand=True)
        self.bri_badge_stage = self._reg_widget(
            M3BadgePill(
                bri_row, f"{bri_val}%", self.theme, ui,
                bg_role="surface_container_highest", fg_role="on_surface",
                outer_bg=self.theme["surface_container"],
                font_px=9.8, pad_x=8, height_dp=22,
            ),
            "surface_container",
        )
        self.bri_badge_stage.pack(side="right", padx=(ui.dp(6), 0))

        # Bottom action row: Start/Stop morphing button + Rotate 90° icon button
        actions = tk.Frame(sb, bg=self.theme["surface_container"], bd=0)
        actions.pack(fill="x")
        self._reg_frame(actions, "surface_container")
        actions.columnconfigure(0, weight=1)

        self.btn_toggle = self._reg_widget(
            M3Button(
                actions,
                text="Запустити",
                command=self.toggle_engine,
                theme=self.theme,
                ui=ui,
                kind="filled",
                icon="play",
                height_dp=42,
                font_px=13,
                weight="Bold",
                outer_bg=self.theme["surface_container"],
                expand_width=True,
            ),
            "surface_container",
        )
        self.btn_toggle.grid(row=0, column=0, sticky="ew", padx=(0, ui.dp(8)))

        self.btn_rotate = self._reg_widget(
            M3IconButton(
                actions, "rotate", self._rotate_quick, self.theme, ui,
                size_dp=42, kind="tonal", radius_dp=14, icon_dp=17,
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.btn_rotate.grid(row=0, column=1)

        # ── Card 2: Live Telemetry & Sparkline ──
        tel_card = self._reg_card(
            parent, outer_role="surface", radius=24, pad_x=14, pad_y=10,
            role="surface_container", border=True, fill_height=True,
        )
        tel_card.pack(fill="both", expand=True)
        tb = tel_card.body

        t_hdr = tk.Frame(tb, bg=self.theme["surface_container"], bd=0)
        t_hdr.pack(fill="x", pady=(0, ui.dp(8)))
        self._reg_frame(t_hdr, "surface_container")

        self._reg_label(
            t_hdr, "ТЕЛЕМЕТРІЯ ПК", font_px=10, weight="bold",
            bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(side="left")

        self.dev_mini_lbl = self._reg_label(
            t_hdr, "локально", font_px=9.8,
            bg_role="surface_container", fg_role="outline",
        )
        self.dev_mini_lbl.pack(side="right")

        # 2x2 KPI tile grid
        grid = tk.Frame(tb, bg=self.theme["surface_container"], bd=0)
        grid.pack(fill="x", pady=(0, ui.dp(8)))
        self._reg_frame(grid, "surface_container")
        grid.columnconfigure(0, weight=1, uniform="kpi")
        grid.columnconfigure(1, weight=1, uniform="kpi")

        self.kpi_ram = self._reg_widget(M3KpiTile(grid, "RAM", self.theme, ui, height_dp=60), "surface_container")
        self.kpi_vram = self._reg_widget(M3KpiTile(grid, "VRAM", self.theme, ui, height_dp=60), "surface_container")
        self.kpi_cpu = self._reg_widget(M3KpiTile(grid, "CPU", self.theme, ui, height_dp=60), "surface_container")
        self.kpi_gpu = self._reg_widget(M3KpiTile(grid, "GPU", self.theme, ui, height_dp=60), "surface_container")

        self.kpi_ram.grid(row=0, column=0, sticky="ew", padx=(0, ui.dp(4)), pady=(0, ui.dp(6)))
        self.kpi_vram.grid(row=0, column=1, sticky="ew", padx=(ui.dp(4), 0), pady=(0, ui.dp(6)))
        self.kpi_cpu.grid(row=1, column=0, sticky="ew", padx=(0, ui.dp(4)))
        self.kpi_gpu.grid(row=1, column=1, sticky="ew", padx=(ui.dp(4), 0))

        # Sparkline graph
        self.sparkline = self._reg_widget(
            M3Sparkline(tb, self.theme, ui, height_dp=64, outer_bg=self.theme["surface_container"]),
            "surface_container",
        )
        self.sparkline.pack(fill="x", pady=(0, ui.dp(6)))

        # Compact cooling strip
        self.cooling_lbl = self._reg_label(
            tb, "Рідина: —  ·  Помпа: —  ·  Вент.: —",
            font_px=10.2,
            bg_role="surface_container", fg_role="on_surface_variant",
        )
        self.cooling_lbl.pack(anchor="w")

        # App own resource footprint readout
        self.app_res_lbl = self._reg_label(
            tb, "Програма: CPU —  ·  RAM —",
            font_px=9.8,
            bg_role="surface_container", fg_role="outline",
        )
        self.app_res_lbl.pack(anchor="w", pady=(ui.dp(3), 0))

    # ------------------------------------------------------------------
    # Right Column — 3-Tab Expressive Studio
    # ------------------------------------------------------------------

    def _build_right_column(self, parent: tk.Frame) -> None:
        ui = self.ui

        self.tab_bar = self._reg_widget(
            M3SegmentedBar(
                parent,
                items=[
                    ("display", "Екран і метрики", "metrics"),
                    ("device", "Пристрій", "device"),
                    ("system", "Система", "settings"),
                ],
                active_key=self._active_tab,
                on_select=self._switch_tab,
                theme=self.theme,
                ui=ui,
                height_dp=42,
                font_px=12.2,
                emphasis="primary",
                outer_bg=self.theme["surface"],
            ),
            "surface",
        )
        self.tab_bar.pack(fill="x", pady=(0, ui.dp(12)))

        # Container holding the 3 tab pages
        self.tab_container = tk.Frame(parent, bg=self.theme["surface"], bd=0)
        self.tab_container.pack(fill="both", expand=True)
        self._reg_frame(self.tab_container, "surface")

        self.tabs: Dict[str, tk.Frame] = {}
        for key in ("display", "device", "system"):
            f = tk.Frame(self.tab_container, bg=self.theme["surface"], bd=0)
            self._reg_frame(f, "surface")
            self.tabs[key] = f

        self._build_tab_display(self.tabs["display"])
        self._build_tab_device(self.tabs["device"])
        self._build_tab_system(self.tabs["system"])

        self.tabs["display"].pack(fill="both", expand=True)

    def _switch_tab(self, key: str) -> None:
        if key == self._active_tab or key not in self.tabs:
            return
        self.tabs[self._active_tab].pack_forget()
        self._active_tab = key
        self.tabs[key].pack(fill="both", expand=True)

    # ── Tab 1: Екран і метрики ──

    def _build_tab_display(self, parent: tk.Frame) -> None:
        ui = self.ui

        # Card 1: Display mode + contextual sub-panel
        mode_card = self._reg_card(
            parent, outer_role="surface", radius=24, pad_x=16, pad_y=12,
            role="surface_container", border=True,
        )
        mode_card.pack(fill="x", pady=(0, ui.dp(10)))
        mb = mode_card.body

        self._reg_label(
            mb, "РЕЖИМ ВІДОБРАЖЕННЯ", font_px=10.2, weight="bold",
            bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(anchor="w", pady=(0, ui.dp(8)))

        self.mode_bar = self._reg_widget(
            M3SegmentedBar(
                mb,
                items=[
                    ("metrics", "Метрики", "metrics"),
                    ("carousel", "Карусель", "carousel"),
                    ("clock", "Годинник", "clock"),
                    ("web", "Веб", "web"),
                ],
                active_key=self.settings.get("mode", "metrics"),
                on_select=self._select_mode,
                theme=self.theme,
                ui=ui,
                height_dp=40,
                font_px=12,
                emphasis="tonal",
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.mode_bar.pack(fill="x")

        # Contextual sub-panel container
        self.ctx_frame = tk.Frame(mb, bg=self.theme["surface_container"], bd=0)
        self.ctx_frame.pack(fill="x", pady=(ui.dp(10), 0))
        self._reg_frame(self.ctx_frame, "surface_container")

        # Sub-panel A: Style toggle (metrics / clock)
        self.ctx_style = tk.Frame(self.ctx_frame, bg=self.theme["surface_container"], bd=0)
        self._reg_frame(self.ctx_style, "surface_container")
        self._reg_label(
            self.ctx_style, "Стиль LCD екрана", font_px=11.5,
            bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(side="left")
        self.style_bar_inline = self._reg_widget(
            M3SegmentedBar(
                self.ctx_style,
                items=[("expressive", "Expressive", None), ("minimal", "Мінімал", None)],
                active_key=self.settings.get("lcd_style", "expressive"),
                on_select=self._set_lcd_style,
                theme=self.theme,
                ui=ui,
                height_dp=32,
                font_px=11.2,
                emphasis="tonal",
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.style_bar_inline.configure(width=ui.dp(208))
        self.style_bar_inline.pack(side="right")

        # Sub-panel B: Carousel slide timing
        self.ctx_carousel = tk.Frame(self.ctx_frame, bg=self.theme["surface_container"], bd=0)
        self._reg_frame(self.ctx_carousel, "surface_container")
        self._reg_label(
            self.ctx_carousel, "Час слайда", font_px=11.5,
            bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(side="left")
        self.slide_chips_inline = self._reg_widget(
            M3MiniChips(
                self.ctx_carousel,
                values=[(2.0, "2с"), (3.0, "3с"), (5.0, "5с"), (10.0, "10с")],
                active_val=float(self.settings.get("slide_time", 3.0)),
                on_select=self._set_slide_time_val,
                theme=self.theme,
                ui=ui,
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.slide_chips_inline.pack(side="right", padx=(ui.dp(10), 0))
        self.slide_stepper_inline = self._reg_widget(
            M3Stepper(
                self.ctx_carousel, self.var_slide_time, 1.0, 60.0, 0.5, "{:.1f} с",
                self._apply_slide_time, self.theme, ui, width_dp=136, height_dp=32,
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.slide_stepper_inline.pack(side="right")

        # Sub-panel C: Web URL input
        self.ctx_web = tk.Frame(self.ctx_frame, bg=self.theme["surface_container"], bd=0)
        self._reg_frame(self.ctx_web, "surface_container")
        self.ctx_web.columnconfigure(0, weight=1)
        self.url_field = self._reg_widget(
            M3TextField(
                self.ctx_web, self.var_url, self.theme, ui,
                on_submit=self._apply_url, height_dp=36,
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.url_field.grid(row=0, column=0, sticky="ew", padx=(0, ui.dp(8)))
        self.btn_apply_url = self._reg_widget(
            M3Button(
                self.ctx_web, "Застосувати", self._apply_url, self.theme, ui,
                kind="tonal", height_dp=36, font_px=11.5,
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.btn_apply_url.grid(row=0, column=1)
        fps_row = tk.Frame(self.ctx_web, bg=self.theme["surface_container"], bd=0)
        fps_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(ui.dp(6), 0))
        self._reg_frame(fps_row, "surface_container")
        self._reg_label(
            fps_row, "FPS / Стиснення",
            font_px=10.5, bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(side="left")
        self.web_fps_chips = self._reg_widget(
            M3MiniChips(
                fps_row,
                values=[(0.0, "Макс"), (15.0, "15"), (5.0, "5"), (1.0, "1")],
                active_val=float(self.settings.get("web_fps", 0.0)),
                on_select=self._set_web_fps,
                theme=self.theme,
                ui=ui,
                height_dp=24,
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.web_fps_chips.pack(side="right")

        self.web_ds_btn = self._reg_widget(
            M3Button(
                fps_row,
                text="320p",
                command=self._toggle_web_downscale,
                theme=self.theme,
                ui=ui,
                kind="tonal" if self.settings.get("web_downscale", True) else "outlined",
                height_dp=24,
                font_px=10.2,
                weight="Bold",
                outer_bg=self.theme["surface_container"],
                min_width_dp=54,
            ),
            "surface_container",
        )
        self.web_ds_btn.pack(side="right", padx=(0, ui.dp(8)))

        self._update_context_panel()

        # Card 2: Quick Presets
        preset_card = self._reg_card(
            parent, outer_role="surface", radius=24, pad_x=16, pad_y=10,
            role="surface_container", border=True,
        )
        preset_card.pack(fill="x", pady=(0, ui.dp(10)))
        pb = preset_card.body

        self._reg_label(
            pb, "ШВИДКІ ПРЕСЕТИ", font_px=10.2, weight="bold",
            bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(anchor="w", pady=(0, ui.dp(8)))

        self.preset_bar = self._reg_widget(
            M3SegmentedBar(
                pb,
                items=[(k, label, None) for k, (label, _) in PRESETS.items()],
                active_key="",
                on_select=self._apply_preset,
                theme=self.theme,
                ui=ui,
                height_dp=36,
                font_px=11.8,
                emphasis="tonal",
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.preset_bar.pack(fill="x")

        # Card 3: 3x3 Shape-Morphing Metrics Matrix
        metrics_card = self._reg_card(
            parent, outer_role="surface", radius=24, pad_x=16, pad_y=12,
            role="surface_container", border=True, fill_height=True,
        )
        metrics_card.pack(fill="both", expand=True)
        mtb = metrics_card.body

        m_hdr = tk.Frame(mtb, bg=self.theme["surface_container"], bd=0)
        m_hdr.pack(fill="x", pady=(0, ui.dp(10)))
        self._reg_frame(m_hdr, "surface_container")

        self._reg_label(
            m_hdr, "МЕТРИКИ ДЛЯ ВІДОБРАЖЕННЯ", font_px=10.2, weight="bold",
            bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(side="left")

        self.count_badge = self._reg_widget(
            M3BadgePill(
                m_hdr, f"{len(self._visible_from_ui())} / {len(METRICS)} обрано",
                self.theme, ui,
                bg_role="primary_container", fg_role="on_primary_container",
                outer_bg=self.theme["surface_container"],
                font_px=9.8, pad_x=9, height_dp=21,
            ),
            "surface_container",
        )
        self.count_badge.pack(side="right")

        m_grid = tk.Frame(mtb, bg=self.theme["surface_container"], bd=0)
        m_grid.pack(fill="x", expand=False)
        self._reg_frame(m_grid, "surface_container")
        for c in range(3):
            m_grid.columnconfigure(c, weight=1, uniform="mchip")
        for r in range(3):
            m_grid.rowconfigure(r, weight=0)

        self.metric_chips: Dict[str, M3MetricChip] = {}
        for idx, (k, (title, sub)) in enumerate(METRICS.items()):
            r, c = divmod(idx, 3)
            chip = self._reg_widget(
                M3MetricChip(
                    m_grid,
                    key=k,
                    title=title,
                    subtitle=sub,
                    var=self.metric_vars[k],
                    command=self._toggle_metric,
                    theme=self.theme,
                    ui=ui,
                    height_dp=62,
                    outer_bg=self.theme["surface_container"],
                ),
                "surface_container",
            )
            px = (0 if c == 0 else ui.dp(4), 0 if c == 2 else ui.dp(4))
            py = (0 if r == 0 else ui.dp(4), 0 if r == 2 else ui.dp(4))
            chip.grid(row=r, column=c, sticky="nsew", padx=px, pady=py)
            self.metric_chips[k] = chip

    # ── Tab 2: Пристрій ──

    def _build_tab_device(self, parent: tk.Frame) -> None:
        ui = self.ui

        # Card 1: Orientation
        ori_card = self._reg_card(
            parent, outer_role="surface", radius=24, pad_x=18, pad_y=13,
            role="surface_container", border=True,
        )
        ori_card.pack(fill="x", pady=(0, ui.dp(10)))
        ob = ori_card.body

        self._reg_label(
            ob, "ДИСПЛЕЙ KRAKEN Z", font_px=10.2, weight="bold",
            bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(anchor="w", pady=(0, ui.dp(8)))

        self.ori_bar = self._reg_widget(
            M3SegmentedBar(
                ob,
                items=[(str(d), f"{d}°", None) for d in ORIENTATIONS],
                active_key=str(int(self.settings.get("orientation", 0))),
                on_select=self._apply_orientation,
                theme=self.theme,
                ui=ui,
                height_dp=38,
                font_px=12.8,
                emphasis="tonal",
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.ori_bar.pack(fill="x")

        ori_sep = tk.Frame(ob, bg=self.theme["outline_variant"], height=1, bd=0)
        ori_sep.pack(fill="x", pady=(ui.dp(10), ui.dp(10)))
        self._reg_frame(ori_sep, "outline_variant")

        bri_val = int(self.settings.get("brightness", DEFAULTS["brightness"]))
        bri_hdr = tk.Frame(ob, bg=self.theme["surface_container"], bd=0)
        bri_hdr.pack(fill="x")
        self._reg_frame(bri_hdr, "surface_container")
        self._reg_label(
            bri_hdr, "Яскравість екрана", font_px=12, weight="bold",
            bg_role="surface_container", fg_role="on_surface",
        ).pack(side="left")
        self.bri_badge_tab = self._reg_widget(
            M3BadgePill(
                bri_hdr, f"{bri_val}%", self.theme, ui,
                bg_role="primary_container", fg_role="on_primary_container",
                outer_bg=self.theme["surface_container"],
                font_px=9.8, pad_x=9, height_dp=22,
            ),
            "surface_container",
        )
        self.bri_badge_tab.pack(side="right")
        self.bri_chips = self._reg_widget(
            M3MiniChips(
                bri_hdr,
                values=[(0.0, "0%"), (25.0, "25%"), (50.0, "50%"), (75.0, "75%"), (100.0, "100%")],
                active_val=float(bri_val),
                on_select=lambda v: self._on_brightness_commit(int(round(v))),
                theme=self.theme,
                ui=ui,
                height_dp=24,
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.bri_chips.pack(side="right", padx=(0, ui.dp(8)))

        self.bri_slider_tab = self._reg_widget(
            M3Slider(
                ob,
                value=bri_val,
                min_val=0,
                max_val=100,
                step=1,
                on_change=self._on_brightness_live,
                on_commit=self._on_brightness_commit,
                theme=self.theme,
                ui=ui,
                height_dp=28,
                icon="brightness",
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.bri_slider_tab.pack(fill="x", pady=(ui.dp(6), 0))

        # Card 2: Update Timings
        tim_card = self._reg_card(
            parent, outer_role="surface", radius=24, pad_x=18, pad_y=13,
            role="surface_container", border=True,
        )
        tim_card.pack(fill="x", pady=(0, ui.dp(10)))
        tb = tim_card.body

        self._reg_label(
            tb, "ТАЙМІНГИ ОНОВЛЕННЯ", font_px=10.2, weight="bold",
            bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(anchor="w", pady=(0, ui.dp(12)))

        # Interval row
        r1 = tk.Frame(tb, bg=self.theme["surface_container"], bd=0)
        r1.pack(fill="x", pady=(0, ui.dp(12)))
        self._reg_frame(r1, "surface_container")
        l1 = tk.Frame(r1, bg=self.theme["surface_container"], bd=0)
        l1.pack(side="left")
        self._reg_frame(l1, "surface_container")
        self._reg_label(l1, "Інтервал оновлення метрик", font_px=12.5, weight="bold", bg_role="surface_container", fg_role="on_surface").pack(anchor="w")
        self.interval_chips = self._reg_widget(
            M3MiniChips(
                l1,
                values=[(0.5, "0.5с"), (1.0, "1с"), (2.0, "2с"), (5.0, "5с")],
                active_val=float(self.settings.get("interval", 2.0)),
                on_select=self._set_interval_val,
                theme=self.theme, ui=ui, outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.interval_chips.pack(anchor="w", pady=(ui.dp(6), 0))
        self.interval_stepper = self._reg_widget(
            M3Stepper(
                r1, self.var_interval, 0.5, 60.0, 0.5, "{:.1f} с",
                self._apply_interval, self.theme, ui, width_dp=148, height_dp=36,
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.interval_stepper.pack(side="right", anchor="center")

        sep = tk.Frame(tb, bg=self.theme["outline_variant"], height=1, bd=0)
        sep.pack(fill="x", pady=(0, ui.dp(12)))
        self._reg_frame(sep, "outline_variant")

        # Slide time row
        r2 = tk.Frame(tb, bg=self.theme["surface_container"], bd=0)
        r2.pack(fill="x")
        self._reg_frame(r2, "surface_container")
        l2 = tk.Frame(r2, bg=self.theme["surface_container"], bd=0)
        l2.pack(side="left")
        self._reg_frame(l2, "surface_container")
        self._reg_label(l2, "Тривалість слайда каруселі", font_px=12.5, weight="bold", bg_role="surface_container", fg_role="on_surface").pack(anchor="w")
        self.slide_chips_tab = self._reg_widget(
            M3MiniChips(
                l2,
                values=[(2.0, "2с"), (3.0, "3с"), (5.0, "5с"), (10.0, "10с")],
                active_val=float(self.settings.get("slide_time", 3.0)),
                on_select=self._set_slide_time_val,
                theme=self.theme, ui=ui, outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.slide_chips_tab.pack(anchor="w", pady=(ui.dp(6), 0))
        self.slide_stepper_tab = self._reg_widget(
            M3Stepper(
                r2, self.var_slide_time, 1.0, 60.0, 0.5, "{:.1f} с",
                self._apply_slide_time, self.theme, ui, width_dp=148, height_dp=36,
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.slide_stepper_tab.pack(side="right", anchor="center")

        # Card 3: Theme & LCD Style
        look_card = self._reg_card(
            parent, outer_role="surface", radius=24, pad_x=18, pad_y=13,
            role="surface_container", border=True, fill_height=True,
        )
        look_card.pack(fill="both", expand=True)
        lb = look_card.body

        self._reg_label(
            lb, "ОФОРМЛЕННЯ ТА СТИЛЬ LCD", font_px=10.2, weight="bold",
            bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(anchor="w", pady=(0, ui.dp(10)))

        self.theme_card_row = self._reg_widget(
            M3ThemeCardRow(
                lb,
                active_key=self.settings.get("theme", DEFAULT_THEME_KEY),
                on_select=self._set_theme,
                theme=self.theme,
                ui=ui,
                height_dp=60,
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.theme_card_row.pack(fill="x", pady=(0, ui.dp(14)))

        srow = tk.Frame(lb, bg=self.theme["surface_container"], bd=0)
        srow.pack(fill="x")
        self._reg_frame(srow, "surface_container")
        self._reg_label(
            srow, "Компонування на екрані Kraken", font_px=12, weight="bold",
            bg_role="surface_container", fg_role="on_surface",
        ).pack(side="left")

        self.style_bar_tab = self._reg_widget(
            M3SegmentedBar(
                srow,
                items=[("expressive", "Expressive", None), ("minimal", "Мінімал", None)],
                active_key=self.settings.get("lcd_style", "expressive"),
                on_select=self._set_lcd_style,
                theme=self.theme,
                ui=ui,
                height_dp=34,
                font_px=11.5,
                emphasis="tonal",
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.style_bar_tab.configure(width=ui.dp(220))
        self.style_bar_tab.pack(side="right")

    # ── Tab 3: Система ──

    def _build_tab_system(self, parent: tk.Frame) -> None:
        ui = self.ui

        # Card 1: Windows Integration
        win_card = self._reg_card(
            parent, outer_role="surface", radius=24, pad_x=18, pad_y=16,
            role="surface_container", border=True,
        )
        win_card.pack(fill="x", pady=(0, ui.dp(12)))
        wb = win_card.body

        self._reg_label(
            wb, "ІНТЕГРАЦІЯ З WINDOWS", font_px=10.2, weight="bold",
            bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(anchor="w", pady=(0, ui.dp(12)))

        # Switch row 1
        sw1_row = tk.Frame(wb, bg=self.theme["surface_container"], bd=0)
        sw1_row.pack(fill="x", pady=(0, ui.dp(12)))
        self._reg_frame(sw1_row, "surface_container")
        sw1_txt = tk.Frame(sw1_row, bg=self.theme["surface_container"], bd=0)
        sw1_txt.pack(side="left")
        self._reg_frame(sw1_txt, "surface_container")
        self._reg_label(sw1_txt, "Запускати разом з Windows", font_px=12.5, weight="bold", bg_role="surface_container", fg_role="on_surface").pack(anchor="w")
        self._reg_label(sw1_txt, "Автоматичний запуск у фоні зі згортанням у трей", font_px=10.2, bg_role="surface_container", fg_role="on_surface_variant").pack(anchor="w")
        self.sw_autostart = self._reg_widget(
            M3Switch(sw1_row, self.var_autostart, self._apply_autostart, self.theme, ui, outer_bg=self.theme["surface_container"]),
            "surface_container",
        )
        self.sw_autostart.pack(side="right")

        sep = tk.Frame(wb, bg=self.theme["outline_variant"], height=1, bd=0)
        sep.pack(fill="x", pady=(0, ui.dp(12)))
        self._reg_frame(sep, "outline_variant")

        # Switch row 2
        sw2_row = tk.Frame(wb, bg=self.theme["surface_container"], bd=0)
        sw2_row.pack(fill="x")
        self._reg_frame(sw2_row, "surface_container")
        sw2_txt = tk.Frame(sw2_row, bg=self.theme["surface_container"], bd=0)
        sw2_txt.pack(side="left")
        self._reg_frame(sw2_txt, "surface_container")
        self._reg_label(sw2_txt, "Згортати в трей при закритті", font_px=12.5, weight="bold", bg_role="surface_container", fg_role="on_surface").pack(anchor="w")
        self._reg_label(sw2_txt, "Кнопка закриття ховає вікно замість зупинки сервісу", font_px=10.2, bg_role="surface_container", fg_role="on_surface_variant").pack(anchor="w")
        self.sw_tray = self._reg_widget(
            M3Switch(sw2_row, self.var_tray, self._save_and_refresh, self.theme, ui, outer_bg=self.theme["surface_container"]),
            "surface_container",
        )
        self.sw_tray.pack(side="right")

        # Card 2: Diagnostics & Configuration
        diag_card = self._reg_card(
            parent, outer_role="surface", radius=24, pad_x=18, pad_y=16,
            role="surface_container", border=True, fill_height=True,
        )
        diag_card.pack(fill="both", expand=True)
        db = diag_card.body

        self._reg_label(
            db, "ДІАГНОСТИКА ТА КОНФІГУРАЦІЯ", font_px=10.2, weight="bold",
            bg_role="surface_container", fg_role="on_surface_variant",
        ).pack(anchor="w", pady=(0, ui.dp(12)))

        self.diag_vals: Dict[str, tk.Label] = {}
        rows_info = [
            ("kraken", "Статус Kraken Z"),
            ("gpu", "Відеокарта NVIDIA (NVML)"),
            ("web", "Веб-рендерер Playwright"),
            ("app_res", "Ресурси Kraken Stats"),
            ("cfg", "Файл налаштувань"),
        ]
        for key, label_text in rows_info:
            row = tk.Frame(db, bg=self.theme["surface_container"], bd=0)
            row.pack(fill="x", pady=ui.dp(5))
            self._reg_frame(row, "surface_container")
            self._reg_label(row, label_text, font_px=11.5, bg_role="surface_container", fg_role="on_surface_variant").pack(side="left")
            val_lbl = self._reg_label(row, "—", font_px=11.2, weight="bold", bg_role="surface_container", fg_role="on_surface")
            val_lbl.pack(side="right")
            self.diag_vals[key] = val_lbl

        # Footer action buttons
        btn_row = tk.Frame(db, bg=self.theme["surface_container"], bd=0)
        btn_row.pack(fill="x", side="bottom", pady=(ui.dp(16), 0))
        self._reg_frame(btn_row, "surface_container")

        self.btn_open_dir = self._reg_widget(
            M3Button(
                btn_row, "Відкрити папку налаштувань", self._open_settings_dir,
                self.theme, ui, kind="tonal", icon="folder", height_dp=38, font_px=11.5,
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.btn_open_dir.pack(side="left", padx=(0, ui.dp(8)))

        self.btn_reset = self._reg_widget(
            M3Button(
                btn_row, "Скинути налаштування", self._reset_settings,
                self.theme, ui, kind="outlined", icon="reset", height_dp=38, font_px=11.5,
                outer_bg=self.theme["surface_container"],
            ),
            "surface_container",
        )
        self.btn_reset.pack(side="left")

    # ------------------------------------------------------------------
    # Window Drag / Minimize / Restore
    # ------------------------------------------------------------------

    def _drag_start(self, e) -> None:
        self._drag_origin = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def _drag_move(self, e) -> None:
        x = e.x_root - self._drag_origin[0]
        y = e.y_root - self._drag_origin[1]
        self.root.geometry(f"+{x}+{y}")

    def _minimize(self) -> None:
        self._ui_visible = False
        if self.tray is not None:
            self.root.withdraw()
            _trim_working_set()
        else:
            self._restore_override_needed = True
            self.root.overrideredirect(False)
            self.root.iconify()

    def _on_unmap(self, e=None) -> None:
        if e is not None and e.widget is self.root:
            self._ui_visible = False

    def _on_map(self, e=None) -> None:
        if e is not None and e.widget is not self.root:
            return
        if self._restore_override_needed and self.root.state() == "normal":
            self._restore_override_needed = False
            self.root.overrideredirect(True)
            _apply_win11_rounded_corners(self.root)
        if self.root.state() == "normal" and not self._ui_visible:
            self._ui_visible = True
            self._refresh_on_restore()

    def _refresh_on_restore(self) -> None:
        if self._closing:
            return
        self._update_app_resources_once()
        if self._last_vals:
            self._update_telemetry_ui(self._last_vals, connected=self._kraken_connected)
        if self.engine and self.engine.is_alive():
            self.engine.trigger_refresh()
        else:
            self._render_local_preview()

    # ------------------------------------------------------------------
    # Live Theme Hot-Swapping
    # ------------------------------------------------------------------

    def _set_theme(self, key: str) -> None:
        if key == self.settings.get("theme"):
            return
        self.settings["theme"] = key
        self.theme = get_theme(key)
        save_settings(self.settings)

        self.root.configure(bg=self.theme["outline_variant"])
        for frame, role in self._bg_frames:
            try:
                frame.configure(bg=self.theme[role])
            except Exception:
                pass
        for lbl, bg_role, fg_role in self._labels:
            try:
                lbl.configure(bg=self.theme[bg_role], fg=self.theme[fg_role])
            except Exception:
                pass
        for card, outer_role in self._cards:
            card.apply_theme(self.theme, outer_bg=self.theme[outer_role])
        for w, outer_role in self._themed_widgets:
            w.apply_theme(self.theme, outer_bg=self.theme[outer_role])

        self.swatch_bar.set_active(key)
        self.theme_card_row.set_active(key)
        self._refresh_header_icon()
        self.preview_canvas.configure(bg=self.theme["surface_container"])
        self._render_local_preview()

        if self.engine and self.engine.is_alive():
            self.engine.trigger_refresh()

    # ------------------------------------------------------------------
    # Preview Compositor (Hardware Bezel + Circular 2x Mask)
    # ------------------------------------------------------------------

    def _ensure_bezel_cache(self, size: int) -> None:
        key = (size, self.theme["surface_container"] + self.theme["primary"] + self.theme["outline_variant"])
        if self._bezel_cache_key == key and self._bezel_base is not None:
            return
        sw = size * _SS
        th = self.theme
        canvas = Image.new("RGBA", (sw, sw), hex_to_rgba(th["surface_container"], 255))
        d = ImageDraw.Draw(canvas)
        cx = cy = sw / 2.0
        r_glow = sw / 2.0 - 2 * _SS
        ar, ag, ab = hex_to_rgb(th["primary"])
        d.ellipse([cx - r_glow, cy - r_glow, cx + r_glow, cy + r_glow], outline=(ar, ag, ab, 65), width=int(2.5 * _SS))
        r_outer = sw / 2.0 - 6 * _SS
        d.ellipse(
            [cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer],
            fill=hex_to_rgba("#0D0C12", 255),
            outline=hex_to_rgba(th["outline_variant"], 220),
            width=int(1.6 * _SS),
        )
        inner_ss = int(sw - 22 * _SS)
        mask_ss = Image.new("L", (inner_ss, inner_ss), 0)
        ImageDraw.Draw(mask_ss).ellipse([0, 0, inner_ss - 1, inner_ss - 1], fill=255)
        offset_ss = int((sw - inner_ss) / 2.0)

        # Store downscaled 1x bezel, mask, and geometry for <1.5ms live 15 FPS compositing
        base_1x = canvas.resize((size, size), Image.LANCZOS).convert("RGB")
        inner_1x = max(16, int(round(inner_ss / _SS)))
        mask_1x = mask_ss.resize((inner_1x, inner_1x), Image.LANCZOS)
        offset_1x = int(round(offset_ss / _SS))

        self._bezel_base = base_1x
        self._bezel_mask = mask_1x
        self._bezel_inner_px = inner_1x
        self._bezel_offset = offset_1x
        self._bezel_cache_key = key

    def _display_preview_image(self, lcd_img: Image.Image) -> None:
        size = self.ui.dp(self._pv_dp)
        th = self.theme
        self._ensure_bezel_cache(size)
        frame = self._bezel_base.copy()
        inner_px = self._bezel_inner_px
        lcd_resized = lcd_img.convert("RGB").resize((inner_px, inner_px), Image.BILINEAR)
        frame.paste(lcd_resized, (self._bezel_offset, self._bezel_offset), self._bezel_mask)

        self._preview_photo = ImageTk.PhotoImage(frame)
        self.preview_canvas.configure(bg=th["surface_container"])
        self.preview_canvas.delete("all")
        self.preview_canvas.create_image(0, 0, anchor="nw", image=self._preview_photo)

    def _on_engine_preview(self, img: Image.Image) -> None:
        """Thread-safe latest-frame preview slot so high-FPS streams never flood Tk."""
        self._has_engine_preview = True
        if not self._is_ui_visible():
            return
        with self._pending_preview_lock:
            self._pending_preview = img
            need_schedule = not self._preview_drain_scheduled
            if need_schedule:
                self._preview_drain_scheduled = True
        if need_schedule and not self._closing:
            try:
                self.root.after(0, self._drain_engine_preview)
            except Exception:
                with self._pending_preview_lock:
                    self._preview_drain_scheduled = False

    def _drain_engine_preview(self) -> None:
        with self._pending_preview_lock:
            img = self._pending_preview
            self._pending_preview = None
            self._preview_drain_scheduled = False
        if img is not None and not self._closing:
            self._display_preview_image(img)

    def _render_local_preview(self) -> None:
        mode = self.settings.get("mode", "metrics")
        lcd_style = self.settings.get("lcd_style", "expressive")
        keys = [k for k in self._visible_from_ui() if k in METRICS]

        vals = self._last_vals
        if mode == "clock":
            img = render_clock_lcd(theme=self.theme, lcd_style=lcd_style)
        elif mode == "web":
            img = render_web_placeholder_lcd(self.settings.get("url", ""), theme=self.theme, lcd_style=lcd_style)
        elif mode == "carousel":
            avail = [k for k in keys if k in vals]
            if avail:
                idx = self._local_slide_idx % len(avail)
                k = avail[idx]
                p, t = vals[k]
                nm, sub = METRICS[k]
                img = render_carousel_lcd(f"{nm} · {sub}", t, p, idx + 1, len(avail), theme=self.theme, lcd_style=lcd_style)
            else:
                img = render_clock_lcd(theme=self.theme, lcd_style=lcd_style)
        else:
            blocks, _ = build_blocks_and_lines(keys, vals)
            img = render_metrics_lcd(blocks, theme=self.theme, lcd_style=lcd_style) if blocks else render_clock_lcd(theme=self.theme, lcd_style=lcd_style)

        self._display_preview_image(img)

    def _preview_tick(self) -> None:
        if self._closing:
            return
        if self._is_ui_visible() and not self._has_engine_preview and self.engine and self.engine.is_alive():
            try:
                if os.path.exists(PREVIEW_PATH):
                    mtime = os.path.getmtime(PREVIEW_PATH)
                    if mtime != self._preview_mtime:
                        self._preview_mtime = mtime
                        img = Image.open(PREVIEW_PATH).convert("RGB")
                        self._display_preview_image(img)
            except Exception:
                pass
        self.root.after(3000, self._preview_tick)

    def _update_app_resources_once(self) -> None:
        if not self._is_ui_visible():
            return
        try:
            stats = self._res_tracker.sample()
        except Exception:
            return
        self._last_res = stats
        cpu = stats["cpu_pct"]
        tot = stats["total_mb"]
        ch = stats["child_mb"]
        np = stats["proc_count"]
        if ch >= 1.0:
            self.app_res_lbl.configure(text=f"Програма: CPU {cpu:.1f}%  ·  RAM {tot:.0f} МБ (+Web)")
            self.diag_vals["app_res"].configure(
                text=f"CPU {cpu:.1f}% · {tot:.0f} МБ (Web {ch:.0f} МБ · {np} пр.)"
            )
        else:
            self.app_res_lbl.configure(text=f"Програма: CPU {cpu:.1f}%  ·  RAM {tot:.0f} МБ")
            self.diag_vals["app_res"].configure(text=f"CPU {cpu:.1f}% · {tot:.0f} МБ (1 пр.)")

    def _poll_app_resources(self) -> None:
        if self._closing:
            return
        if self._is_ui_visible():
            self._update_app_resources_once()
            self.root.after(2000, self._poll_app_resources)
        else:
            self.root.after(3000, self._poll_app_resources)

    # ------------------------------------------------------------------
    # Local Telemetry Polling (when engine is stopped)
    # ------------------------------------------------------------------

    def _poll_local_telemetry(self) -> None:
        if self._closing:
            return
        if not self._is_ui_visible():
            self.root.after(2500, self._poll_local_telemetry)
            return
        running = self.engine is not None and self.engine.is_alive()
        if not running and not self._polling_busy:
            self._polling_busy = True

            def worker() -> None:
                try:
                    vals = collect_pc_metrics(self.nvml, device=None)
                except Exception:
                    vals = {}
                if not self._closing:
                    self.root.after(0, lambda v=vals: self._apply_local_poll(v))

            threading.Thread(target=worker, daemon=True).start()

        delay = 1000 if self.settings.get("mode") == "clock" else 1600
        self.root.after(delay, self._poll_local_telemetry)

    def _apply_local_poll(self, vals: Dict[str, Tuple[float, str]]) -> None:
        self._polling_busy = False
        if self._closing:
            return
        self._update_telemetry_ui(vals, connected=False)
        if self._is_ui_visible() and not (self.engine and self.engine.is_alive()):
            if self.settings.get("mode") == "carousel":
                self._local_slide_idx += 1
            self._render_local_preview()

    def _update_telemetry_ui(self, vals: Dict[str, Tuple[float, str]], connected: bool) -> None:
        self._last_vals = vals
        self._kraken_connected = connected
        if not self._is_ui_visible():
            return

        # KPI Tiles
        if "ram" in vals:
            self.kpi_ram.set_data(vals["ram"][1], vals["ram"][0])
        if "vram" in vals:
            self.kpi_vram.set_data(vals["vram"][1], vals["vram"][0])
        else:
            self.kpi_vram.set_data("—", None)
        if "cpu" in vals:
            self.kpi_cpu.set_data(vals["cpu"][1], vals["cpu"][0])
        if "gpu" in vals:
            gtxt = vals["gpu"][1]
            if "gpu_temp" in vals:
                gtxt = f"{vals['gpu'][1]} · {vals['gpu_temp'][1]}"
            self.kpi_gpu.set_data(gtxt, vals["gpu"][0])
        else:
            self.kpi_gpu.set_data("—", None)

        # Sparkline
        cpu_p = vals.get("cpu", (0.0, ""))[0]
        ram_p = vals.get("ram", (0.0, ""))[0]
        self.sparkline.push_sample(cpu_p, ram_p)

        # Metric chip live readouts
        for k, chip in self.metric_chips.items():
            chip.set_live_value(vals[k][1] if k in vals else "—")

        # Cooling strip
        liq = vals["liquid_temp"][1] if "liquid_temp" in vals else "—"
        pmp = vals["pump"][1] if "pump" in vals else "—"
        fan = vals["fan"][1] if "fan" in vals else "—"
        self.cooling_lbl.configure(text=f"Рідина: {liq}  ·  Помпа: {pmp}  ·  Вент.: {fan}")
        self.dev_mini_lbl.configure(text="Kraken Z" if connected else "локально")
        self._update_diag_labels()

    def _update_diag_labels(self) -> None:
        if self._kraken_connected:
            self.diag_vals["kraken"].configure(text=self._device_name)
        else:
            self.diag_vals["kraken"].configure(text="Очікує запуску")
        self.diag_vals["gpu"].configure(text=self.nvml.gpu_name[:34])
        self.diag_vals["web"].configure(text="Доступний" if is_playwright_available() else "Не знайдено")
        cfg_str = str(SETTINGS_FILE)
        self.diag_vals["cfg"].configure(text=cfg_str if len(cfg_str) <= 38 else "…" + cfg_str[-37:])

    # ------------------------------------------------------------------
    # Settings & Controls Handlers
    # ------------------------------------------------------------------

    def _visible_from_ui(self) -> List[str]:
        return [k for k, v in self.metric_vars.items() if v.get()]

    def _update_context_panel(self) -> None:
        for f in (self.ctx_style, self.ctx_carousel, self.ctx_web):
            f.pack_forget()
        mode = self.settings.get("mode", "metrics")
        if mode == "web":
            self.ctx_web.pack(fill="x")
        elif mode == "carousel":
            self.ctx_carousel.pack(fill="x")
        else:
            self.ctx_style.pack(fill="x")

    def _update_preset_highlight(self) -> None:
        cur = set(self._visible_from_ui())
        matched = ""
        for k, (_lbl, vis) in PRESETS.items():
            if cur == set(vis):
                matched = k
                break
        self.preset_bar.set_active(matched)
        self.count_badge.set_text(f"{len(cur)} / {len(METRICS)} обрано")

    def _save_and_refresh(self) -> None:
        self.settings["interval"] = float(self.var_interval.get())
        self.settings["slide_time"] = float(self.var_slide_time.get())
        self.settings["url"] = self.var_url.get().strip()
        self.settings["start_with_windows"] = bool(self.var_autostart.get())
        self.settings["minimize_to_tray"] = bool(self.var_tray.get())
        self.settings["visible"] = self._visible_from_ui()
        save_settings(self.settings)
        if self.engine and self.engine.is_alive():
            self.engine.trigger_refresh()
        else:
            self._render_local_preview()

    def _select_mode(self, key: str) -> None:
        self.settings["mode"] = key
        self.mode_badge.set_text(MODES.get(key, key))
        self._update_context_panel()
        self._save_and_refresh()

    def _set_lcd_style(self, key: str) -> None:
        self.settings["lcd_style"] = key
        self.style_bar_inline.set_active(key)
        self.style_bar_tab.set_active(key)
        self._save_and_refresh()

    def _apply_preset(self, key: str) -> None:
        if key not in PRESETS:
            return
        vis = PRESETS[key][1]
        for k, var in self.metric_vars.items():
            var.set(k in vis)
            self.metric_chips[k].refresh()
        self._update_preset_highlight()
        self._save_and_refresh()

    def _toggle_metric(self) -> None:
        self._update_preset_highlight()
        self._save_and_refresh()

    def _apply_orientation(self, val_str: str) -> None:
        try:
            deg = int(str(val_str).replace("°", ""))
            if deg in ORIENTATIONS:
                self.settings["orientation"] = deg
                self.ori_badge.set_text(f"{deg}°")
                self.ori_bar.set_active(str(deg))
                self._save_and_refresh()
        except ValueError:
            pass

    def _rotate_quick(self) -> None:
        cur = int(self.settings.get("orientation", 0))
        idx = ORIENTATIONS.index(cur) if cur in ORIENTATIONS else 0
        nxt = ORIENTATIONS[(idx + 1) % len(ORIENTATIONS)]
        self._apply_orientation(str(nxt))

    def _apply_interval(self) -> None:
        v = max(0.5, min(60.0, float(self.var_interval.get())))
        self.var_interval.set(v)
        self.interval_stepper.refresh()
        self.interval_chips.set_active(v)
        self._save_and_refresh()

    def _set_interval_val(self, val: float) -> None:
        self.var_interval.set(val)
        self._apply_interval()

    def _apply_slide_time(self) -> None:
        v = max(1.0, min(60.0, float(self.var_slide_time.get())))
        self.var_slide_time.set(v)
        self.slide_stepper_inline.refresh()
        self.slide_stepper_tab.refresh()
        self.slide_chips_inline.set_active(v)
        self.slide_chips_tab.set_active(v)
        self._save_and_refresh()

    def _set_slide_time_val(self, val: float) -> None:
        self.var_slide_time.set(val)
        self._apply_slide_time()

    def _apply_url(self) -> None:
        self._save_and_refresh()
        if self.engine and self.engine.is_alive():
            self.engine.request_web_reload()

    def _set_web_fps(self, val: float) -> None:
        self.settings["web_fps"] = 0.0 if float(val) <= 0.0 else float(val)
        self.web_fps_chips.set_active(self.settings["web_fps"])
        save_settings(self.settings)
        if self.engine and self.engine.is_alive():
            self.engine.trigger_refresh()

    def _toggle_web_downscale(self) -> None:
        cur = bool(self.settings.get("web_downscale", True))
        nxt = not cur
        self.settings["web_downscale"] = nxt
        self.web_ds_btn.configure_state(kind="tonal" if nxt else "outlined")
        save_settings(self.settings)
        if self.engine and self.engine.is_alive():
            self.engine.request_web_reload()

    def _sync_brightness_ui(self, val: int) -> None:
        txt = f"{val}%"
        self.bri_slider_stage.set_value(val)
        self.bri_slider_tab.set_value(val)
        self.bri_badge_stage.set_text(txt)
        self.bri_badge_tab.set_text(txt)
        self.bri_chips.set_active(float(val))

    def _on_brightness_live(self, val: int) -> None:
        bri = max(0, min(100, int(val)))
        self.settings["brightness"] = bri
        self._sync_brightness_ui(bri)
        now = time.perf_counter()
        if self.engine and self.engine.is_alive() and (now - self._last_bri_push_ts) >= 0.06:
            self._last_bri_push_ts = now
            self.engine.trigger_brightness()

    def _on_brightness_commit(self, val: int) -> None:
        bri = max(0, min(100, int(val)))
        self.settings["brightness"] = bri
        self._sync_brightness_ui(bri)
        save_settings(self.settings)
        self._last_bri_push_ts = time.perf_counter()
        if self.engine and self.engine.is_alive():
            self.engine.trigger_brightness()

    def _apply_autostart(self) -> None:
        set_start_with_windows(bool(self.var_autostart.get()))
        self._save_and_refresh()

    def _open_settings_dir(self) -> None:
        try:
            APP_DIR.mkdir(parents=True, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(str(APP_DIR))
            else:
                subprocess.Popen(["xdg-open", str(APP_DIR)])
        except Exception:
            pass

    def _reset_settings(self) -> None:
        for k, v in DEFAULTS.items():
            self.settings[k] = list(v) if isinstance(v, list) else v
        save_settings(self.settings)

        self.var_interval.set(float(DEFAULTS["interval"]))
        self.var_slide_time.set(float(DEFAULTS["slide_time"]))
        self.var_url.set(str(DEFAULTS["url"]))
        self.var_autostart.set(bool(DEFAULTS["start_with_windows"]))
        self.var_tray.set(bool(DEFAULTS["minimize_to_tray"]))
        set_start_with_windows(False)

        for k, var in self.metric_vars.items():
            var.set(k in DEFAULTS["visible"])
            self.metric_chips[k].refresh()

        self.mode_bar.set_active(DEFAULTS["mode"])
        self.mode_badge.set_text(MODES[DEFAULTS["mode"]])
        self.ori_bar.set_active(str(DEFAULTS["orientation"]))
        self.ori_badge.set_text(f"{DEFAULTS['orientation']}°")
        self._sync_brightness_ui(int(DEFAULTS["brightness"]))
        self.style_bar_inline.set_active(DEFAULTS["lcd_style"])
        self.style_bar_tab.set_active(DEFAULTS["lcd_style"])
        self.interval_stepper.refresh()
        self.interval_chips.set_active(DEFAULTS["interval"])
        self.slide_stepper_inline.refresh()
        self.slide_stepper_tab.refresh()
        self.slide_chips_inline.set_active(DEFAULTS["slide_time"])
        self.slide_chips_tab.set_active(DEFAULTS["slide_time"])
        self.web_fps_chips.set_active(DEFAULTS["web_fps"])
        self.web_ds_btn.configure_state(kind="tonal" if DEFAULTS["web_downscale"] else "outlined")
        self.sw_autostart.refresh()
        self.sw_tray.refresh()

        self._update_context_panel()
        self._update_preset_highlight()
        self._set_theme(DEFAULTS["theme"])

    # ------------------------------------------------------------------
    # Engine Control & Status
    # ------------------------------------------------------------------

    def toggle_engine(self) -> None:
        if self.engine and self.engine.is_alive():
            self.engine.stop()
        else:
            self._start_engine()

    def _start_engine(self) -> None:
        self._has_engine_preview = False
        self.engine = StatsEngine(
            self.settings,
            nvml_helper=self.nvml,
            on_telemetry=lambda vals, lines, meta: self.root.after(0, self._on_engine_telemetry, vals, lines, meta),
            on_status=lambda s: self.root.after(0, self._set_status, s),
            on_stop=lambda: self.root.after(0, self._on_engine_stopped),
            on_preview=self._on_engine_preview,
            ui_visible=self._is_ui_visible,
        )
        self.btn_toggle.configure_state(text="Зупинити", kind="danger", icon="stop", radius_dp=14)
        self.engine.start()

    def _on_engine_telemetry(self, vals: Dict[str, Tuple[float, str]], _lines: List[str], meta: Dict[str, Any]) -> None:
        if self._closing:
            return
        self._device_name = meta.get("device_name", self._device_name)
        self._update_telemetry_ui(vals, connected=bool(meta.get("connected", False)))

    def _on_engine_stopped(self) -> None:
        self._kraken_connected = False
        self.btn_toggle.configure_state(text="Запустити", kind="filled", icon="play", radius_dp=None)
        self.dev_mini_lbl.configure(text="локально")
        self._update_diag_labels()

    def _set_status(self, text: str) -> None:
        low = text.lower()
        if "помилка" in low or "не знайдено" in low:
            mode = "crit"
        elif any(w in low for w in ("чекаю", "зайнятий", "під'єднуюсь", "не вдалося", "вкажи", "недоступний")):
            mode = "warn"
        elif "зупинено" in low:
            mode = "muted"
        else:
            mode = "ok"
        self.status_pill.set_status(text, dot_mode=mode)

    # ------------------------------------------------------------------
    # Tray & Lifecycle
    # ------------------------------------------------------------------

    def _build_tray(self) -> None:
        try:
            import pystray
            from pystray import MenuItem as Item

            menu = pystray.Menu(
                Item("Показати", lambda icon, item: self.root.after(0, self._show), default=True),
                Item("Старт / Стоп", lambda icon, item: self.root.after(0, self.toggle_engine)),
                Item("Вийти", lambda icon, item: self.root.after(0, self.quit)),
            )
            self.tray = pystray.Icon("kraken_stats", make_icon_image(self.theme), APP_NAME, menu)
            self.tray.run_detached()
        except Exception:
            self.tray = None

    def _show(self) -> None:
        self.root.deiconify()
        self.root.overrideredirect(True)
        self.root.update_idletasks()
        _apply_win11_rounded_corners(self.root)
        _enable_taskbar_icon(self.root)
        _bring_to_front(self.root)
        self._ui_visible = True
        self._refresh_on_restore()

    def _on_close(self) -> None:
        if self.settings.get("minimize_to_tray", True) and self.tray is not None:
            self._ui_visible = False
            self.root.withdraw()
            _trim_working_set()
            return
        self.quit()

    def quit(self) -> None:
        self._closing = True
        if self._show_event:
            try:
                import ctypes

                ctypes.windll.kernel32.CloseHandle(self._show_event)
            except Exception:
                pass
            self._show_event = None
        if self.engine and self.engine.is_alive():
            self.engine.stop()
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:
                pass
        self.nvml.shutdown()
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self, start_minimized: bool = False, start_engine: bool = True) -> None:
        self._build_tray()
        if start_minimized and self.tray is not None:
            self._ui_visible = False
            self.root.withdraw()
            _trim_working_set()
        else:
            self._ui_visible = True
            self.root.after(80, lambda: (_enable_taskbar_icon(self.root), _bring_to_front(self.root)))
        if start_engine:
            self._start_engine()
        self.root.mainloop()


def main() -> None:
    _set_dpi_aware()
    register_ui_font()
    if not _single_instance():
        if "--minimized" not in sys.argv and _signal_existing_instance():
            return
        _show_already_running_dialog()
        return
    app = App(load_settings())
    app.run(start_minimized=("--minimized" in sys.argv))


if __name__ == "__main__":
    main()
