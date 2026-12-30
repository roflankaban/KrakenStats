"""Recovered & enhanced backend engine for Kraken Stats (settings, telemetry, Kraken Z USB, Playwright)."""

from __future__ import annotations

import base64
from collections import OrderedDict, deque
import gc
import io
import json
import math
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

import liquidctl
import psutil
import pynvml
from PIL import Image

from lcd_renderer import (
    SCREEN,
    SS,
    render_carousel_lcd,
    render_clock_lcd,
    render_metrics_lcd,
)
from m3_theme import DEFAULT_THEME_KEY, THEMES, get_theme
from media_downscaler import (
    MAX_KRAKEN_GIF_BYTES,
    VideoDownscaler,
    downscale_image_bytes,
    prepare_kraken_gif,
    read_mp4_range,
)

APP_NAME = "Kraken Stats"
APP_DIR = Path(os.environ.get("APPDATA", tempfile.gettempdir())) / "KrakenStats"
SETTINGS_FILE = APP_DIR / "settings.json"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "KrakenStats"
PREVIEW_PATH = os.path.join(tempfile.gettempdir(), "kraken_z_stats.png")

ORIENTATIONS = (0, 90, 180, 270)
LCD_STYLES = ("expressive", "minimal")

METRICS: Dict[str, Tuple[str, str]] = {
    "ram": ("RAM", "використання"),
    "vram": ("VRAM", "використання"),
    "cpu": ("CPU", "навантаження"),
    "gpu": ("GPU", "навантаження"),
    "gpu_temp": ("GPU", "температура"),
    "liquid_temp": ("Рідина", "температура"),
    "pump": ("Помпа", "оборотів"),
    "fan": ("Вентилятор", "оборотів"),
    "gpu_clock": ("GPU", "частота"),
}

MODES: Dict[str, str] = {
    "metrics": "Метрики",
    "carousel": "Карусель",
    "clock": "Годинник",
    "web": "Веб-сторінка",
}

PRESETS: Dict[str, Tuple[str, List[str]]] = {
    "base": ("RAM+VRAM", ["ram", "vram"]),
    "gaming": ("Ігри", ["gpu", "gpu_temp", "vram", "cpu"]),
    "cooling": ("Охолодж.", ["liquid_temp", "pump", "fan"]),
    "all": ("Усе", list(METRICS.keys())),
}

DEFAULTS: Dict[str, Any] = {
    "interval": 2.0,
    "start_with_windows": False,
    "minimize_to_tray": True,
    "orientation": 0,
    "brightness": 100,
    "visible": ["ram", "vram"],
    "mode": "metrics",
    "url": "",
    "slide_time": 3.0,
    "web_fps": 0.0,  # 0.0 = uncapped max hardware FPS
    "web_downscale": True,
    "theme": DEFAULT_THEME_KEY,
    "lcd_style": "expressive",
}


# ---------------------------------------------------------------------------
# Settings & Windows Autorun
# ---------------------------------------------------------------------------

def load_settings() -> Dict[str, Any]:
    s = dict(DEFAULTS)
    raw_data: Dict[str, Any] = {}
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                raw_data = data
                s.update(data)
    except Exception:
        pass

    if not isinstance(s.get("visible"), list):
        s["visible"] = list(DEFAULTS["visible"])
    else:
        s["visible"] = [k for k in s["visible"] if k in METRICS]

    if not isinstance(s.get("url"), str):
        s["url"] = ""

    if raw_data.get("mode") not in MODES:
        old = s.get("modes") or []
        s["mode"] = next((m for m in old if m in MODES), "metrics")

    if s.get("theme") not in THEMES:
        s["theme"] = DEFAULT_THEME_KEY

    if s.get("lcd_style") not in LCD_STYLES:
        s["lcd_style"] = "expressive"

    try:
        deg = int(s.get("orientation", 0))
        s["orientation"] = deg if deg in ORIENTATIONS else 0
    except Exception:
        s["orientation"] = 0

    try:
        s["interval"] = max(0.5, min(60.0, float(s.get("interval", 2.0))))
    except Exception:
        s["interval"] = 2.0

    try:
        s["slide_time"] = max(1.0, min(60.0, float(s.get("slide_time", 3.0))))
    except Exception:
        s["slide_time"] = 3.0

    try:
        wf = float(s.get("web_fps", 0.0))
        s["web_fps"] = 0.0 if wf <= 0.0 else max(0.5, min(60.0, wf))
    except Exception:
        s["web_fps"] = 0.0

    s["web_downscale"] = bool(s.get("web_downscale", True))

    try:
        s["brightness"] = max(0, min(100, int(s.get("brightness", DEFAULTS["brightness"]))))
    except Exception:
        s["brightness"] = int(DEFAULTS["brightness"])

    return s


def save_settings(s: Dict[str, Any]) -> None:
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def set_start_with_windows(enabled: bool) -> None:
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            RUN_KEY,
            0,
            winreg.KEY_SET_VALUE,
        )
        if enabled:
            if getattr(sys, "frozen", False):
                cmd = f'"{sys.executable}" --minimized'
            else:
                script = os.path.abspath(sys.argv[0] if sys.argv else __file__)
                cmd = f'"{sys.executable}" "{script}" --minimized'
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass
        winreg.CloseKey(key)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Thread-safe NVML & PC Telemetry
# ---------------------------------------------------------------------------

def get_ram() -> Tuple[float, str]:
    vm = psutil.virtual_memory()
    return (
        float(vm.percent),
        f"{vm.used / 1073741824:.1f} / {vm.total / 1073741824:.0f} GB",
    )


def get_vram(handle) -> Tuple[float, str]:
    mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
    pct = (100.0 * mem.used / mem.total) if mem.total else 0.0
    return (
        float(pct),
        f"{mem.used / 1073741824:.1f} / {mem.total / 1073741824:.0f} GB",
    )


class NVMLHelper:
    """Thread-safe NVML wrapper shared between UI preview and StatsEngine."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._initialized = False
        self._handle = None
        self.gpu_name: str = "Не виявлено"
        self.init()

    def init(self) -> bool:
        with self._lock:
            if self._initialized and self._handle is not None:
                return True
            try:
                pynvml.nvmlInit()
                self._initialized = True
                if pynvml.nvmlDeviceGetCount() > 0:
                    self._handle = pynvml.nvmlDeviceGetHandleByIndex(0)
                    raw = pynvml.nvmlDeviceGetName(self._handle)
                    self.gpu_name = raw.decode("utf-8", "ignore") if isinstance(raw, bytes) else str(raw)
                    return True
            except Exception:
                self._handle = None
                self.gpu_name = "Недоступно"
            return False

    def read_gpu_metrics(self) -> Dict[str, Tuple[float, str]]:
        vals: Dict[str, Tuple[float, str]] = {}
        with self._lock:
            h = self._handle
            if h is None:
                return vals
            try:
                vals["vram"] = get_vram(h)
            except Exception:
                pass
            try:
                t = pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU)
                vals["gpu_temp"] = (min(100.0, t / 90.0 * 100.0), f"{t} °C")
            except Exception:
                pass
            try:
                u = pynvml.nvmlDeviceGetUtilizationRates(h)
                vals["gpu"] = (float(u.gpu), f"{u.gpu} %")
            except Exception:
                pass
            try:
                c = pynvml.nvmlDeviceGetClockInfo(h, pynvml.NVML_CLOCK_GRAPHICS)
                vals["gpu_clock"] = (min(100.0, c / 3000.0 * 100.0), f"{c} МГц")
            except Exception:
                pass
        return vals

    def shutdown(self) -> None:
        with self._lock:
            if self._initialized:
                try:
                    pynvml.nvmlShutdown()
                except Exception:
                    pass
                self._initialized = False
                self._handle = None


def collect_pc_metrics(
    nvml_helper: Optional[NVMLHelper],
    device: Any = None,
    needed_keys: Optional[Set[str]] = None,
) -> Dict[str, Tuple[float, str]]:
    """Collect available RAM, GPU, CPU, and optional Kraken cooling metrics.

    When ``needed_keys`` is provided, only polls sensors required for that set
    (returning ``{}`` immediately when empty).
    """
    vals: Dict[str, Tuple[float, str]] = {}
    if needed_keys is not None and not needed_keys:
        return vals

    if needed_keys is None or "ram" in needed_keys:
        try:
            vals["ram"] = get_ram()
        except Exception:
            pass

    if nvml_helper is not None and (
        needed_keys is None or bool(needed_keys & {"vram", "gpu", "gpu_temp", "gpu_clock"})
    ):
        vals.update(nvml_helper.read_gpu_metrics())

    if needed_keys is None or "cpu" in needed_keys:
        try:
            c = float(psutil.cpu_percent(interval=None))
            vals["cpu"] = (c, f"{c:.0f} %")
        except Exception:
            pass

    if device is not None and (
        needed_keys is None or bool(needed_keys & {"liquid_temp", "pump", "fan"})
    ):
        try:
            for key, val in device.get_status():
                if "Liquid temperature" in key:
                    vals["liquid_temp"] = (min(100.0, float(val) / 70.0 * 100.0), f"{float(val):.1f} °C")
                elif "Pump speed" in key:
                    vals["pump"] = (min(100.0, float(val) / 3000.0 * 100.0), f"{float(val):.0f} об/хв")
                elif "Fan speed" in key:
                    vals["fan"] = (min(100.0, float(val) / 3000.0 * 100.0), f"{float(val):.0f} об/хв")
        except Exception:
            pass

    return vals


class AppResourceTracker:
    """Lightweight CPU% and RSS MB tracker for KrakenStats and its child process tree."""

    def __init__(self) -> None:
        self._me = psutil.Process(os.getpid())
        self._cpu_count = max(1, psutil.cpu_count(logical=True) or 1)
        self._procs: Dict[int, psutil.Process] = {self._me.pid: self._me}
        try:
            self._me.cpu_percent(interval=None)
        except Exception:
            pass

    def sample(self) -> Dict[str, Any]:
        live_pids: Set[int] = set()
        app_mb = 0.0
        child_mb = 0.0
        cpu_raw = 0.0

        try:
            children = self._me.children(recursive=True)
        except Exception:
            children = []

        for p in [self._me, *children]:
            try:
                pid = p.pid
                live_pids.add(pid)
                cached = self._procs.get(pid)
                if cached is None:
                    cached = p
                    self._procs[pid] = cached
                    cached.cpu_percent(interval=None)
                else:
                    cpu_raw += float(cached.cpu_percent(interval=None))
                rss_mb = cached.memory_info().rss / (1024 * 1024)
                if pid == self._me.pid:
                    app_mb = rss_mb
                else:
                    child_mb += rss_mb
            except (psutil.NoSuchProcess, psutil.AccessDenied, Exception):
                continue

        # Prune exited child processes
        for old_pid in list(self._procs.keys()):
            if old_pid not in live_pids and old_pid != self._me.pid:
                self._procs.pop(old_pid, None)

        return {
            "cpu_pct": max(0.0, cpu_raw / self._cpu_count),
            "total_mb": app_mb + child_mb,
            "app_mb": app_mb,
            "child_mb": child_mb,
            "proc_count": max(1, len(live_pids)),
        }


def build_blocks_and_lines(
    visible_keys: List[str],
    vals: Dict[str, Tuple[float, str]],
) -> Tuple[List[Tuple[str, str, float]], List[str]]:
    blocks: List[Tuple[str, str, float]] = []
    lines: List[str] = []
    for k in visible_keys:
        if k not in METRICS or k not in vals:
            continue
        pct, text = vals[k]
        name, sub = METRICS[k]
        blocks.append((f"{name} · {sub}", text, pct))
        lines.append(f"{name}: {text}  ({pct:.0f}%)")
    return blocks, lines


# ---------------------------------------------------------------------------
# Headless Web Browser (Playwright + system Chrome/Edge)
# ---------------------------------------------------------------------------

def is_playwright_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Fast Kraken Z (0x1E71:0x3008) LCD Transfer & Ultra-Fast CDP Web Capture
# ---------------------------------------------------------------------------

def _rotate_for_kraken(
    img: Image.Image,
    orientation_deg: int = 0,
    resolution: Tuple[int, int] = (SCREEN, SCREEN),
) -> Image.Image:
    if img.size != resolution:
        img = img.resize(resolution, Image.BILINEAR)
    deg = int(orientation_deg) % 360
    if deg == 90:
        return img.transpose(Image.ROTATE_270)
    if deg == 180:
        return img.transpose(Image.ROTATE_180)
    if deg == 270:
        return img.transpose(Image.ROTATE_90)
    return img


def image_to_rgb0_bytes(
    img: Image.Image,
    orientation_deg: int = 0,
    resolution: Tuple[int, int] = (SCREEN, SCREEN),
) -> bytes:
    """Fast C-level RGB -> RGB0 byte conversion matching KrakenZ3._prepare_static_file."""
    rgba = _rotate_for_kraken(img, orientation_deg, resolution).convert("RGBA")
    rgba.putalpha(0)
    return rgba.tobytes()


class FastKrakenLCD:
    """Double-buffered (bucket 0/1 ping-pong) large-chunk WinUSB uploader for Kraken Z (0x1E71:0x3008)."""

    _CHUNK_LADDER = (409600, 131072, 65536, 32768, 16384, 8192, 4096, 512)

    def __init__(self, device) -> None:
        self.device = device
        self._payload_len = SCREEN * SCREEN * 4  # 409,600 bytes
        self._header = bytes([
            0x12, 0xFA, 0x01, 0xE8,
            0xAB, 0xCD, 0xEF, 0x98,
            0x76, 0x54, 0x32, 0x10,
            0x02, 0x00, 0x00, 0x00,
        ]) + self._payload_len.to_bytes(4, "little")
        data_size = math.ceil((len(self._header) + self._payload_len) / 1024)  # 401
        self._size_bytes = list(data_size.to_bytes(2, "little"))
        self._offsets = [
            list((0).to_bytes(2, "little")),
            list(data_size.to_bytes(2, "little")),
        ]
        self._chunk_idx = 0
        self._initialized = False
        self._used = [False, False]
        self._next_bucket = 0
        self.disabled = False
        self.last_error = ""
        self._consecutive_failures = 0

    @property
    def chunk_size(self) -> int:
        return self._CHUNK_LADDER[self._chunk_idx]

    @staticmethod
    def is_compatible(device) -> bool:
        return (
            device is not None
            and getattr(device, "bulk_device", None) is not None
            and getattr(device, "lcd_resolution", None) == (SCREEN, SCREEN)
            and hasattr(device, "_setup_bucket")
            and hasattr(device, "_switch_bucket")
            and hasattr(device, "_delete_bucket")
            and hasattr(device, "_delete_all_buckets")
        )

    def _hid_write_expect(self, cmd: List[int], expect_prefix: bytes, max_attempts: int = 32) -> Optional[List[int]]:
        """Write HID command and wait specifically for expected reply prefix (ignores stray 0x75 reports)."""
        dev = self.device
        dev._write(cmd)
        for _ in range(max_attempts):
            msg = dev._read()
            if msg and bytes(msg[:2]) == expect_prefix:
                return msg
        return None

    def _delete_bucket_safe(self, bucket_idx: int) -> bool:
        msg = self._hid_write_expect([0x32, 0x02, bucket_idx], b"\x33\x02")
        return bool(msg and msg[14] == 0x1)

    def _setup_bucket_safe(
        self,
        bucket_idx: int,
        offset_bytes: List[int],
        size_bytes: Optional[List[int]] = None,
    ) -> bool:
        sb = self._size_bytes if size_bytes is None else size_bytes
        msg = self._hid_write_expect(
            [
                0x32, 0x01,
                bucket_idx, bucket_idx + 1,
                offset_bytes[0], offset_bytes[1],
                sb[0], sb[1],
                0x1,
            ],
            b"\x33\x01",
        )
        return bool(msg and msg[14] == 0x1)

    def _switch_bucket_safe(self, bucket_idx: int, mode: int = 0x4) -> bool:
        msg = self._hid_write_expect([0x38, 0x01, mode, bucket_idx], b"\x39\x01")
        return bool(msg and msg[14] == 0x1)

    def _reset_buckets(self) -> None:
        self._switch_bucket_safe(0, mode=2)  # liquid mode
        for b_i in range(16):
            ok = self._delete_bucket_safe(b_i)
            if not ok and b_i < 2:
                self._delete_bucket_safe(b_i)
        self._used = [False, False]
        self._next_bucket = 0
        self._initialized = True

    def _ensure_initialized(self) -> None:
        if not self._initialized:
            self._reset_buckets()

    def send_rgb0(self, payload: bytes) -> bool:
        """Lossless raw RGB0 path (mode 0x02) using ping-pong buckets 0/1 with separate 20-byte header."""
        if self.disabled or not self.is_compatible(self.device):
            return False
        if len(payload) != self._payload_len:
            self.last_error = f"bad payload len {len(payload)}"
            return False

        dev = self.device
        bd = dev.bulk_device
        try:
            self._ensure_initialized()
            b = self._next_bucket

            # Drain any stray reports before starting transfer
            try:
                dev.device.clear_enqueued_reports()
            except Exception:
                pass

            dev._write_then_read([0x36, 0x03])

            if self._used[b]:
                if not self._delete_bucket_safe(b):
                    self._reset_buckets()
                    b = 0

            if not self._setup_bucket_safe(b, self._offsets[b]):
                # First frame after liquid-mode reset can briefly busy-reject once
                time.sleep(0.02)
                if not self._setup_bucket_safe(b, self._offsets[b]):
                    self.last_error = f"setup_bucket({b}) failed"
                    self._initialized = False
                    return self._record_failure()

            ack = self._hid_write_expect([0x36, 0x01, b], b"\x37\x01")
            if not ack:
                self.last_error = f"0x36 0x01 ({b}) no ack"
                self._initialized = False
                return self._record_failure()

            # Separate 20-byte header write required by Kraken Z firmware
            h_written = bd.write(0x2, self._header)
            if h_written != len(self._header):
                self.last_error = f"header write {h_written}/{len(self._header)}"
                try:
                    dev._write([0x36, 0x02])
                except Exception:
                    pass
                self._initialized = False
                return self._record_failure()

            chunk_size = self._CHUNK_LADDER[self._chunk_idx]
            for i in range(0, self._payload_len, chunk_size):
                chunk = payload[i : i + chunk_size]
                written = bd.write(0x2, chunk)
                if written != len(chunk):
                    self.last_error = f"chunk {chunk_size} wrote {written}/{len(chunk)}"
                    try:
                        dev._write([0x36, 0x02])
                    except Exception:
                        pass
                    self._initialized = False
                    if self._chunk_idx + 1 < len(self._CHUNK_LADDER):
                        # Negotiating smaller chunk size is not a fatal failure
                        self._chunk_idx += 1
                        return False
                    return self._record_failure()

            dev._write([0x36, 0x02])
            if not self._switch_bucket_safe(b):
                self.last_error = f"switch_bucket({b}) failed"
                self._initialized = False
                return self._record_failure()

            self._used[b] = True
            self._next_bucket = 1 - b
            self._consecutive_failures = 0
            self.last_error = ""
            return True
        except Exception as e:
            self.last_error = f"{type(e).__name__}: {e}"
            self._initialized = False
            return self._record_failure()

    def send_native_gif(self, gif_bytes: bytes) -> bool:
        """Upload a full animated GIF89a once into bucket 0 (mode 0x01) for 24-60 FPS hardware playback."""
        if self.disabled or not self.is_compatible(self.device):
            return False
        if not gif_bytes or len(gif_bytes) > MAX_KRAKEN_GIF_BYTES:
            self.last_error = f"bad native gif len {len(gif_bytes) if gif_bytes else 0}"
            return False

        dev = self.device
        bd = dev.bulk_device
        header = bytes([
            0x12, 0xFA, 0x01, 0xE8,
            0xAB, 0xCD, 0xEF, 0x98,
            0x76, 0x54, 0x32, 0x10,
            0x01, 0x00, 0x00, 0x00,
        ]) + len(gif_bytes).to_bytes(4, "little")
        size_kb = math.ceil((len(header) + len(gif_bytes)) / 1024)
        size_bytes = list(size_kb.to_bytes(2, "little"))

        try:
            self._reset_buckets()
            try:
                dev.device.clear_enqueued_reports()
            except Exception:
                pass

            dev._write_then_read([0x36, 0x03])

            if not self._setup_bucket_safe(0, [0x0, 0x0], size_bytes):
                time.sleep(0.02)
                if not self._setup_bucket_safe(0, [0x0, 0x0], size_bytes):
                    self.last_error = "setup_bucket(0) native gif failed"
                    self._initialized = False
                    return self._record_failure()

            ack = self._hid_write_expect([0x36, 0x01, 0], b"\x37\x01")
            if not ack:
                self.last_error = "0x36 0x01 (0) native gif no ack"
                self._initialized = False
                return self._record_failure()

            h_written = bd.write(0x2, header)
            if h_written != len(header):
                self.last_error = f"native gif header write {h_written}/{len(header)}"
                try:
                    dev._write([0x36, 0x02])
                except Exception:
                    pass
                self._initialized = False
                return self._record_failure()

            chunk_size = self._CHUNK_LADDER[self._chunk_idx]
            plen = len(gif_bytes)
            for i in range(0, plen, chunk_size):
                chunk = gif_bytes[i : i + chunk_size]
                written = bd.write(0x2, chunk)
                if written != len(chunk):
                    self.last_error = f"native gif chunk {chunk_size} wrote {written}/{len(chunk)}"
                    try:
                        dev._write([0x36, 0x02])
                    except Exception:
                        pass
                    self._initialized = False
                    if self._chunk_idx + 1 < len(self._CHUNK_LADDER):
                        self._chunk_idx += 1
                        return False
                    return self._record_failure()

            dev._write([0x36, 0x02])
            if not self._switch_bucket_safe(0):
                time.sleep(0.04)
                if not self._switch_bucket_safe(0):
                    self.last_error = "switch_bucket(0) native gif failed"
                    self._initialized = False
                    return self._record_failure()

            # Force full bucket reset when returning to 401 KB RGB0 ping-pong later
            self._initialized = False
            self._consecutive_failures = 0
            self.last_error = ""
            return True
        except Exception as e:
            self.last_error = f"{type(e).__name__}: {e}"
            self._initialized = False
            return self._record_failure()

    def send_image(self, img: Image.Image, orientation_deg: int = 0) -> bool:
        return self.send_rgb0(image_to_rgb0_bytes(img, orientation_deg))

    def _record_failure(self) -> bool:
        self._consecutive_failures += 1
        if self._consecutive_failures >= 4:
            self.disabled = True
        return False


_VIDEO_EXTS = (".mp4", ".webm", ".mov", ".m4v", ".mkv")
_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")


class WebBrowser:
    """Headless Chrome/Edge (Playwright + CDP + same-origin authenticated 320x320 media downscaler)."""

    def __init__(self, downscale_enabled: Optional[Callable[[], bool]] = None) -> None:
        self.pw = None
        self.browser = None
        self.page = None
        self.cdp = None
        self.video_ds = VideoDownscaler()
        self._downscale_enabled = downscale_enabled or (lambda: True)
        self._gif_raw_cache: "OrderedDict[str, bytes]" = OrderedDict()
        self.failed = False
        self.current_url: Optional[str] = None

    def _cache_raw_gif(self, url: str, body: bytes) -> None:
        if not url or not body or len(body) > 32 * 1024 * 1024:
            return
        self._gif_raw_cache.pop(url, None)
        self._gif_raw_cache[url] = body
        while len(self._gif_raw_cache) > 1:
            self._gif_raw_cache.popitem(last=False)

    def clear_raw_gif(self, url: str) -> None:
        self._gif_raw_cache.pop(url, None)

    def get_gif_bytes(
        self,
        url: str,
        fallback_url: str = "",
        allow_video: bool = False,
    ) -> Optional[Tuple[bytes, str]]:
        """Fetch raw GIF bytes (or short isGifVideo MP4 fallback) using the authenticated browser context."""
        if not url:
            return None
        cached = self._gif_raw_cache.get(url)
        if cached is not None:
            self._gif_raw_cache.move_to_end(url)
            return cached, "gif"
        try:
            resp = self.page.context.request.get(url, timeout=15000)
            if resp.ok:
                ctype = (resp.headers.get("content-type") or "").lower()
                body = resp.body()
                if body[:6] in (b"GIF87a", b"GIF89a"):
                    self._cache_raw_gif(url, body)
                    return body, "gif"
                if (
                    allow_video
                    and len(body) <= 25 * 1024 * 1024
                    and (ctype.startswith("video/") or body[4:8] == b"ftyp")
                ):
                    return body, "video"
        except Exception:
            pass
        if allow_video and fallback_url and fallback_url != url:
            try:
                resp = self.page.context.request.get(fallback_url, timeout=15000)
                if resp.ok:
                    ctype = (resp.headers.get("content-type") or "").lower()
                    body = resp.body()
                    if (
                        len(body) <= 25 * 1024 * 1024
                        and (ctype.startswith("video/") or body[4:8] == b"ftyp")
                    ):
                        return body, "video"
            except Exception:
                pass
        return None

    def get_active_gif_info(self) -> Optional[Tuple[str, str, bool]]:
        """Detect active GIF via slideshow ``currentMedia`` (blob / isGifVideo) or generic visible <img>."""
        if self.page is None:
            return None
        try:
            res = self.page.evaluate(
                """() => {
                    try {
                        if (typeof currentMedia !== 'undefined' && currentMedia && currentMedia.url) {
                            if (typeof isTransitioning !== 'undefined' && isTransitioning) return null;
                            const rawUrl = String(currentMedia.url);
                            const absUrl = new URL(rawUrl, location.href).href;
                            const pathLow = new URL(absUrl).pathname.toLowerCase();
                            if (currentMedia.isGifVideo) {
                                const pb = currentMedia.playbackUrl
                                    ? new URL(String(currentMedia.playbackUrl), location.href).href
                                    : absUrl;
                                return { url: absUrl, fallbackUrl: pb, isGifVideo: true };
                            }
                            if (pathLow.endsWith('.gif')) {
                                return { url: absUrl, fallbackUrl: absUrl, isGifVideo: false };
                            }
                            return null;
                        }
                    } catch (e) {}
                    const isVis = (el) => {
                        const s = getComputedStyle(el);
                        if (s.display === 'none' || s.visibility === 'hidden' || parseFloat(s.opacity) <= 0.1) return false;
                        const r = el.getBoundingClientRect();
                        return r.width >= 140 || r.height >= 140;
                    };
                    for (const v of document.querySelectorAll('video')) {
                        if (isVis(v) && v.readyState >= 2) return null;
                    }
                    let bestUrl = null;
                    let bestArea = 0;
                    for (const img of document.querySelectorAll('img')) {
                        if (!img.complete || img.naturalWidth <= 0 || !isVis(img)) continue;
                        const src = img.currentSrc || img.src || '';
                        if (!src) continue;
                        let p = '';
                        try { p = new URL(src, location.href).pathname.toLowerCase(); }
                        catch (e) { p = src.split('?')[0].toLowerCase(); }
                        if (!p.endsWith('.gif')) continue;
                        const r = img.getBoundingClientRect();
                        const area = r.width * r.height;
                        if (area > bestArea) {
                            bestArea = area;
                            bestUrl = src;
                        }
                    }
                    return bestUrl ? { url: bestUrl, fallbackUrl: bestUrl, isGifVideo: false } : null;
                }"""
            )
            if isinstance(res, dict) and res.get("url"):
                u = str(res["url"])
                fb = str(res.get("fallbackUrl") or u)
                return u, fb, bool(res.get("isGifVideo", False))
            return None
        except Exception:
            return None

    def get_active_gif_url(self) -> Optional[str]:
        info = self.get_active_gif_info()
        return info[0] if info is not None else None

    def _cookie_header_for(self, url: str) -> str:
        try:
            cookies = self.page.context.cookies([url])
            return "; ".join(f"{c['name']}={c['value']}" for c in cookies if c.get("name"))
        except Exception:
            return ""

    def _route_handler(self, route) -> None:
        try:
            req = route.request
            url = req.url
            if not self._downscale_enabled():
                route.continue_()
                return
            if not url.startswith(("http://", "https://")):
                route.continue_()
                return

            path_low = urlparse(url).path.lower()
            rtype = req.resource_type

            # Videos -> cookie-authenticated local 320p MP4 fulfilled on the SAME origin
            if rtype == "media" or path_low.endswith(_VIDEO_EXTS):
                cookie_hdr = self._cookie_header_for(url)
                referer = req.headers.get("referer", "")
                mp4_path = self.video_ds.get_or_transcode(url, cookie_header=cookie_hdr, referer=referer)
                if mp4_path is not None:
                    status, headers, body = read_mp4_range(mp4_path, req.headers.get("range"))
                    route.fulfill(status=status, headers=headers, body=body)
                    return
                # Transparent fallback: play original video directly (no redirect loop!)
                route.continue_()
                return

            # Static images & animated GIFs -> local 320x320 downscale (GIF -> anim WebP)
            is_img = (
                rtype == "image"
                or path_low.endswith(_IMAGE_EXTS)
                or "/images/" in path_low
                or "/upscaled/" in path_low
            )
            if is_img:
                resp = route.fetch(timeout=15000)
                ctype = (resp.headers.get("content-type") or "").lower()
                if ctype.startswith("image/") and ctype != "image/svg+xml":
                    body = resp.body()
                    ct_base = ctype.split(";", 1)[0].strip().lower()
                    if ct_base == "image/gif" or body[:6] in (b"GIF87a", b"GIF89a") or path_low.endswith(".gif"):
                        self._cache_raw_gif(url, body)
                    small_body, small_ct = downscale_image_bytes(body, ctype, url)
                    headers = dict(resp.headers)
                    headers["content-type"] = small_ct
                    headers["content-length"] = str(len(small_body))
                    headers.pop("content-encoding", None)
                    route.fulfill(status=resp.status, headers=headers, body=small_body)
                    return
                route.fulfill(response=resp)
                return

            route.continue_()
        except Exception:
            try:
                route.continue_()
            except Exception:
                pass

    def ensure(self) -> bool:
        if self.page is not None:
            return True
        if self.failed:
            return False
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.failed = True
            return False

        try:
            self.pw = sync_playwright().start()
            launch_args = [
                "--autoplay-policy=no-user-gesture-required",
                "--mute-audio",
                "--disable-background-timer-throttling",
                "--disable-renderer-backgrounding",
                "--disable-extensions",
                "--disable-sync",
                "--disable-default-apps",
                "--disable-component-update",
                "--disable-background-networking",
                "--disable-crash-reporter",
                "--disable-breakpad",
                "--no-first-run",
                "--no-default-browser-check",
                "--renderer-process-limit=1",
                "--disable-site-isolation-trials",
                "--disable-features=Translate,BackForwardCache,MediaRouter,OptimizationHints,SpareRendererForSitePerProcess,ProcessPerSiteUpToMainFrameThreshold",
                "--disk-cache-size=16777216",
                "--gpu-program-cache-size-kb=8192",
                "--js-flags=--max-old-space-size=96",
            ]
            for channel in ("chrome", "msedge"):
                try:
                    self.browser = self.pw.chromium.launch(
                        channel=channel,
                        headless=True,
                        args=launch_args,
                    )
                    break
                except Exception:
                    continue
            if self.browser is None:
                raise RuntimeError("chrome/msedge недоступні")
            self.page = self.browser.new_page(
                viewport={"width": SCREEN, "height": SCREEN},
                device_scale_factor=1,
                ignore_https_errors=True,
            )
            self.page.route("**/*", self._route_handler)
            try:
                self.cdp = self.page.context.new_cdp_session(self.page)
            except Exception:
                self.cdp = None
            return True
        except Exception:
            self.failed = True
            self.close()
            return False

    def screenshot(self, url: str, force_reload: bool = False) -> Optional[Image.Image]:
        try:
            if self.current_url != url or force_reload:
                self.page.goto(url, wait_until="load", timeout=15000)
                self.current_url = url
                try:
                    self.page.wait_for_load_state("networkidle", timeout=2500)
                except Exception:
                    pass
                time.sleep(0.4)

            if self.cdp is not None:
                try:
                    res = self.cdp.send(
                        "Page.captureScreenshot",
                        {
                            "format": "jpeg",
                            "quality": 82,
                            "fromSurface": True,
                            "optimizeForSpeed": True,
                        },
                    )
                    raw = base64.b64decode(res["data"])
                except Exception:
                    raw = self.page.screenshot(type="jpeg", quality=82)
            else:
                raw = self.page.screenshot(type="jpeg", quality=82)

            img = Image.open(io.BytesIO(raw)).convert("RGB")
            if img.size != (SCREEN, SCREEN):
                img = img.resize((SCREEN, SCREEN), Image.BILINEAR)
            return img
        except Exception:
            self.current_url = None
            return None

    def close(self) -> None:
        for fn in (
            lambda: self.cdp and self.cdp.detach(),
            lambda: self.page and self.page.close(),
            lambda: self.browser and self.browser.close(),
            lambda: self.pw and self.pw.stop(),
        ):
            try:
                fn()
            except Exception:
                pass
        self.cdp = None
        self.page = None
        self.browser = None
        self.pw = None
        self.current_url = None
        self._gif_raw_cache.clear()
        gc.collect()


class WebCaptureWorker(threading.Thread):
    """Dedicated single-thread Playwright CDP producer with native Kraken Z GIF upload & RGB0 streaming."""

    def __init__(
        self,
        get_target: Callable[[], Tuple[str, int, bool]],
        downscale_enabled: Optional[Callable[[], bool]] = None,
    ) -> None:
        super().__init__(daemon=True)
        self._get_target = get_target
        self._downscale_enabled = downscale_enabled or (lambda: True)
        self._stop_event = threading.Event()
        self._need_frame = threading.Event()
        self._frame_ready = threading.Event()
        self._lock = threading.Lock()
        self._slot: Optional[Tuple[Optional[Image.Image], Optional[Tuple[str, bytes]], str, int]] = None
        self._need_frame.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._need_frame.set()
        self._frame_ready.set()

    def wake(self) -> None:
        self._need_frame.set()

    def take_frame(
        self, timeout: float = 0.25, auto_request: bool = True
    ) -> Optional[Tuple[Optional[Image.Image], Optional[Tuple[str, bytes]], str, int]]:
        if not self._frame_ready.wait(timeout):
            return None
        with self._lock:
            item = self._slot
            self._slot = None
            self._frame_ready.clear()
        if item is not None and auto_request:
            # Immediately start capturing next frame in parallel with USB transfer!
            self._need_frame.set()
        return item

    def run(self) -> None:
        wb = WebBrowser(downscale_enabled=self._downscale_enabled)
        active_native_key: Optional[Tuple[str, int]] = None
        skip_native_keys: Set[Tuple[str, int]] = set()
        try:
            while not self._stop_event.is_set():
                if not self._need_frame.wait(0.2):
                    continue
                if self._stop_event.is_set():
                    break
                self._need_frame.clear()

                url, deg, force_reload = self._get_target()
                url = (url or "").strip()
                if url and not url.lower().startswith(("http://", "https://")):
                    url = "https://" + url

                if not url:
                    active_native_key = None
                    self._publish(None, None, "Веб: вкажи URL у налаштуваннях", deg)
                    self._stop_event.wait(0.25)
                    continue

                if not wb.ensure():
                    active_native_key = None
                    self._publish(None, None, "Веб: браузер недоступний", deg)
                    self._stop_event.wait(0.5)
                    continue

                if wb.current_url != url or force_reload:
                    active_native_key = None
                    nav_img = wb.screenshot(url, force_reload=force_reload)
                    if nav_img is None:
                        self._publish(None, None, "Веб: не вдалося оновити", deg)
                        self._stop_event.wait(0.35)
                        continue
                else:
                    nav_img = None

                gif_info = wb.get_active_gif_info()
                if gif_info is not None:
                    gif_url, fb_url, is_gif_video = gif_info
                    key = (gif_url, deg)
                    if key == active_native_key:
                        # Native GIF is already playing smoothly on the pump MCU at 0% CPU
                        self._need_frame.wait(0.30)
                        if not self._stop_event.is_set():
                            self._need_frame.set()
                        continue
                    if key not in skip_native_keys:
                        fetched = wb.get_gif_bytes(gif_url, fallback_url=fb_url, allow_video=is_gif_video)
                        if fetched is not None:
                            raw_bytes, src_kind = fetched
                            prepared = prepare_kraken_gif(
                                raw_bytes,
                                url=gif_url,
                                orientation_deg=deg,
                                source_kind=src_kind,
                            )
                        else:
                            prepared = None
                        wb.clear_raw_gif(gif_url)
                        if prepared is not None:
                            kgif_bytes, preview_img = prepared
                            active_native_key = key
                            self._publish(preview_img, ("native_gif", kgif_bytes), "Веб · Нативний GIF", deg)
                            continue
                        if len(skip_native_keys) > 64:
                            skip_native_keys.clear()
                        skip_native_keys.add(key)
                else:
                    active_native_key = None

                img = nav_img if nav_img is not None else wb.screenshot(url, force_reload=False)
                if img is not None:
                    rgb0 = image_to_rgb0_bytes(img, deg)
                    self._publish(img, ("rgb0", rgb0), f"Веб: {url}", deg)
                else:
                    self._publish(None, None, "Веб: не вдалося оновити", deg)
                    self._stop_event.wait(0.35)
        finally:
            wb.close()

    def _publish(
        self,
        img: Optional[Image.Image],
        encoded: Optional[Tuple[str, bytes]],
        msg: str,
        deg: int,
    ) -> None:
        with self._lock:
            self._slot = (img, encoded, msg, deg)
            self._frame_ready.set()


# ---------------------------------------------------------------------------
# Hardware Discovery & StatsEngine Thread
# ---------------------------------------------------------------------------

def find_kraken():
    for dev in liquidctl.find_liquidctl_devices():
        haystack = (type(dev).__name__ + " " + str(getattr(dev, "description", ""))).lower()
        if "kraken" in haystack:
            return dev
    return None


def ensure_bulk_device(dev) -> bool:
    if getattr(dev, "bulk_device", None) is not None:
        return True
    try:
        from winusbcdc import WinUsbPy
    except ImportError:
        return False

    w = WinUsbPy()
    if not w.find_winusb_device("", dev.vendor_id, dev.product_id):
        return False
    serial = getattr(dev, "serial_number", None)
    if serial and w.parent and serial not in w.parent:
        return False
    w.init_winusb_device_with_path(w.path)
    dev.bulk_device = w
    return True


class StatsEngine(threading.Thread):
    """Keeps Kraken Z connected and pushes Material 3 Expressive frames on schedule."""

    def __init__(
        self,
        settings: Dict[str, Any],
        nvml_helper: NVMLHelper,
        on_telemetry: Callable[[Dict[str, Tuple[float, str]], List[str], Dict[str, Any]], None],
        on_status: Callable[[str], None],
        on_stop: Callable[[], None],
        on_preview: Optional[Callable[[Image.Image], None]] = None,
        ui_visible: Optional[Callable[[], bool]] = None,
    ) -> None:
        super().__init__(daemon=True)
        self.settings = settings
        self.nvml_helper = nvml_helper
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self._web_reload_event = threading.Event()
        self.on_telemetry = on_telemetry
        self.on_status = on_status
        self.on_stop = on_stop
        self.on_preview = on_preview
        self._ui_visible = ui_visible or (lambda: True)
        self.device = None
        self._web_worker: Optional[WebCaptureWorker] = None
        self._fast_lcd: Optional[FastKrakenLCD] = None
        self._slide_idx = 0
        self._stopped = False

    def request_web_reload(self) -> None:
        """Force the web renderer to reload the current URL on the next immediate tick."""
        self._web_reload_event.set()
        if self._web_worker is not None:
            self._web_worker.wake()
        self.wake_event.set()

    def trigger_refresh(self) -> None:
        """Wake the sleep loop immediately so UI changes reflect on the LCD instantly."""
        if self._web_worker is not None:
            self._web_worker.wake()
        self.wake_event.set()

    def trigger_brightness(self) -> None:
        """Wake the main loop immediately to push updated LCD brightness without forcing a screenshot."""
        self.wake_event.set()

    def stop(self) -> None:
        self.stop_event.set()
        self.wake_event.set()
        if self._web_worker is not None:
            self._web_worker.stop()

    def run(self) -> None:
        try:
            self._run_inner()
        except Exception as e:
            self.on_status(f"Помилка рушія: {e}")
        finally:
            if not self._stopped:
                self._stopped = True
                self.on_status("Зупинено.")
                self.on_stop()

    def _collect(
        self, mode: str = "metrics"
    ) -> Tuple[List[Tuple[str, str, float]], List[str], Dict[str, Tuple[float, str]]]:
        keys = [k for k in self.settings.get("visible", DEFAULTS["visible"]) if k in METRICS]
        if self._ui_visible():
            needed: Optional[Set[str]] = None
        elif mode == "clock":
            needed = set()
        else:
            needed = set(keys)
        vals = collect_pc_metrics(self.nvml_helper, device=self.device, needed_keys=needed)
        blocks, lines = build_blocks_and_lines(keys, vals)
        return blocks, lines, vals

    def _run_inner(self) -> None:
        device = find_kraken()
        if device is None:
            self.on_status("Kraken не знайдено — підключи пристрій.")
            self._stopped = True
            self.on_stop()
            return

        self.device = device
        dev_name = str(getattr(device, "description", "NZXT Kraken Z"))
        self.on_status(f"Під'єднуюсь до {dev_name}...")

        connected = False
        while not self.stop_event.is_set() and not connected:
            try:
                device.connect()
                connected = True
            except OSError:
                self.on_status("Пристрій зайнятий (закрий NZXT CAM?) — чекаю 5 с...")
                self.stop_event.wait(5)

        if not connected:
            self._stopped = True
            self.on_stop()
            return

        ensure_bulk_device(device)
        applied_orientation: Optional[int] = None
        applied_brightness: Optional[int] = None
        img_path = PREVIEW_PATH
        self._fast_lcd = FastKrakenLCD(device) if FastKrakenLCD.is_compatible(device) else None
        self._slide_idx = 0
        self.on_status("Працює.")

        last_telemetry_ts = 0.0
        last_preview_ts = 0.0
        last_status_ts = 0.0
        last_rgb0: Optional[bytes] = None
        last_rgb0_deg: Optional[int] = None
        dup_streak = 0
        fps_times: deque = deque()
        meta = {"device_name": dev_name, "connected": True}

        def get_web_target() -> Tuple[str, int, bool]:
            force = self._web_reload_event.is_set()
            if force:
                self._web_reload_event.clear()
            return (
                str(self.settings.get("url") or ""),
                int(self.settings.get("orientation", 0)),
                force,
            )

        def push_preview(frame: Image.Image) -> None:
            nonlocal last_preview_ts
            if self.on_preview is None or not self._ui_visible():
                return
            now = time.perf_counter()
            if now - last_preview_ts >= 1.0 / 15.0:
                last_preview_ts = now
                self.on_preview(frame)

        def send_frame(frame: Image.Image, deg: int, rgb0: Optional[bytes] = None) -> bool:
            if self._fast_lcd is not None and not self._fast_lcd.disabled:
                ok = (
                    self._fast_lcd.send_rgb0(rgb0)
                    if rgb0 is not None
                    else self._fast_lcd.send_image(frame, deg)
                )
                if ok:
                    return True
            frame.save(img_path)
            device.set_screen("lcd", "static", img_path)
            return True

        def apply_brightness_if_needed() -> None:
            nonlocal applied_brightness
            bri = max(0, min(100, int(self.settings.get("brightness", DEFAULTS["brightness"]))))
            if bri != applied_brightness:
                device.set_screen("lcd", "brightness", bri)
                applied_brightness = bri

        try:
            while not self.stop_event.is_set():
                self.wake_event.clear()
                frame_t0 = time.perf_counter()
                mode = self.settings.get("mode", "metrics")

                try:
                    apply_brightness_if_needed()
                    deg = int(self.settings.get("orientation", 0))
                    if deg in ORIENTATIONS and deg != applied_orientation:
                        device.set_screen("lcd", "orientation", deg)
                        applied_orientation = deg
                        last_rgb0 = None
                        dup_streak = 0

                    if mode == "web":
                        # Lazily start dedicated pipelined capture worker
                        if self._web_worker is None or not self._web_worker.is_alive():
                            self._web_worker = WebCaptureWorker(
                                get_web_target,
                                downscale_enabled=lambda: bool(self.settings.get("web_downscale", True)),
                            )
                            self._web_worker.start()

                        item = self._web_worker.take_frame(timeout=0.10, auto_request=False)
                        if item is None:
                            apply_brightness_if_needed()
                            if self._ui_visible():
                                now_t = time.perf_counter()
                                if now_t - last_telemetry_ts >= 2.5:
                                    last_telemetry_ts = now_t
                                    _, lines, vals = self._collect(mode="web")
                                    self.on_telemetry(vals, lines, meta)
                            continue
                        w_img, w_encoded, status_msg, w_deg = item

                        if w_img is not None and w_encoded is not None:
                            enc_kind, w_payload = w_encoded
                            if enc_kind == "native_gif":
                                dup_streak = 0
                                ok = (
                                    self._fast_lcd.send_native_gif(w_payload)
                                    if self._fast_lcd is not None and not self._fast_lcd.disabled
                                    else False
                                )
                                self._web_worker.wake()
                                if ok:
                                    last_rgb0 = None
                                    last_rgb0_deg = None
                                    fps_times.clear()
                                    push_preview(w_img)
                                    mb = len(w_payload) / (1024 * 1024)
                                    self.on_status(f"Веб · Нативний GIF ({mb:.1f} МБ)")
                                    last_status_ts = time.perf_counter()
                                else:
                                    send_frame(w_img, w_deg)
                                    push_preview(w_img)
                            else:
                                is_dup = (w_payload == last_rgb0 and w_deg == last_rgb0_deg)
                                if not is_dup:
                                    dup_streak = 0
                                    # Start capturing next frame immediately in parallel with USB write
                                    self._web_worker.wake()
                                    send_frame(w_img, w_deg, rgb0=w_payload)
                                    last_rgb0 = w_payload
                                    last_rgb0_deg = w_deg
                                    now_p = time.perf_counter()
                                    fps_times.append(now_p)
                                    while fps_times and now_p - fps_times[0] > 1.0:
                                        fps_times.popleft()
                                    push_preview(w_img)
                                else:
                                    # Adaptive static-frame backoff cuts idle screenshot CPU by ~95%
                                    dup_streak += 1
                                    now_p = time.perf_counter()
                                    while fps_times and now_p - fps_times[0] > 1.0:
                                        fps_times.popleft()
                                    dup_sleep = 0.04 if dup_streak <= 2 else (0.12 if dup_streak <= 5 else 0.35)
                                    self.wake_event.wait(dup_sleep)
                                    self._web_worker.wake()

                                now_s = time.perf_counter()
                                if now_s - last_status_ts >= 0.75:
                                    last_status_ts = now_s
                                    fps_val = len(fps_times)
                                    if fps_val > 0:
                                        self.on_status(f"Веб · {fps_val} FPS")
                                    else:
                                        self.on_status("Веб · статичний кадр")
                        else:
                            dup_streak = 0
                            self._web_worker.wake()
                            now_s = time.perf_counter()
                            if now_s - last_status_ts >= 0.75:
                                last_status_ts = now_s
                                self.on_status(status_msg)
                            # Fallback display if web unavailable
                            if last_rgb0 is None:
                                blocks, lines, vals = self._collect()
                                theme = get_theme(self.settings.get("theme", DEFAULT_THEME_KEY))
                                lcd_style = self.settings.get("lcd_style", "expressive")
                                fb = (
                                    render_metrics_lcd(blocks, theme=theme, lcd_style=lcd_style)
                                    if blocks
                                    else render_clock_lcd(theme=theme, lcd_style=lcd_style)
                                )
                                send_frame(fb, deg)
                                push_preview(fb)
                                self.on_telemetry(vals, lines, meta)
                                last_telemetry_ts = now_s

                        # Throttle PC/HID telemetry polling to every 2.5s only while UI is visible
                        if self._ui_visible():
                            now_t = time.perf_counter()
                            if now_t - last_telemetry_ts >= 2.5:
                                last_telemetry_ts = now_t
                                _, lines, vals = self._collect(mode="web")
                                self.on_telemetry(vals, lines, meta)

                        web_fps = float(self.settings.get("web_fps", 0.0))
                        if web_fps > 0.0:
                            rem = (1.0 / web_fps) - (time.perf_counter() - frame_t0)
                            if rem > 0.002:
                                self.wake_event.wait(rem)
                        continue

                    # Leaving web mode: stop capture worker to free Chrome & CPU
                    if self._web_worker is not None:
                        self._web_worker.stop()
                        self._web_worker = None
                        last_rgb0 = None
                        dup_streak = 0
                        fps_times.clear()
                        gc.collect()

                    blocks, lines, vals = self._collect(mode=mode)
                    theme = get_theme(self.settings.get("theme", DEFAULT_THEME_KEY))
                    lcd_style = self.settings.get("lcd_style", "expressive")

                    if mode == "carousel":
                        keys = [k for k in self.settings.get("visible", DEFAULTS["visible"]) if k in vals and k in METRICS]
                        if keys:
                            i = self._slide_idx % len(keys)
                            k = keys[i]
                            p, t = vals[k]
                            nm, sub = METRICS[k]
                            img = render_carousel_lcd(
                                f"{nm} · {sub}", t, p, i + 1, len(keys),
                                theme=theme, lcd_style=lcd_style,
                            )
                            self._slide_idx = i + 1
                        else:
                            img = render_clock_lcd(theme=theme, lcd_style=lcd_style)
                    elif mode == "clock":
                        img = render_clock_lcd(theme=theme, lcd_style=lcd_style)
                    else:
                        img = (
                            render_metrics_lcd(blocks, theme=theme, lcd_style=lcd_style)
                            if blocks
                            else render_clock_lcd(theme=theme, lcd_style=lcd_style)
                        )

                    send_frame(img, deg)
                    push_preview(img)
                    if self._ui_visible():
                        self.on_telemetry(vals, lines, meta)
                    last_telemetry_ts = time.perf_counter()
                except OSError as e:
                    self.on_status(f"Помилка запису на екран: {e}")
                except Exception as e:
                    self.on_status(f"Помилка: {e}")

                mode = self.settings.get("mode", "metrics")
                if mode == "carousel":
                    wait_s = max(1.0, float(self.settings.get("slide_time", 3.0)))
                elif mode == "clock":
                    wait_s = min(1.0, max(0.5, float(self.settings.get("interval", 1.0))))
                else:
                    wait_s = max(0.5, float(self.settings.get("interval", 2.0)))

                self.wake_event.wait(wait_s)
        finally:
            try:
                if self._web_worker is not None:
                    self._web_worker.stop()
                    self._web_worker.join(timeout=2.0)
                    self._web_worker = None
            except Exception:
                pass
            try:
                bd = getattr(device, "bulk_device", None)
                if bd is not None:
                    bd.close_winusb_device()
            except Exception:
                pass
            try:
                device.disconnect()
            except Exception:
                pass
            self._stopped = True
            self.on_status("Зупинено.")
            self.on_stop()
