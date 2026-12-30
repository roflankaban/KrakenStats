"""Local 320x320 media downscaler (images, animated GIFs -> WebP, and HTTP video proxy via ffmpeg)."""

from __future__ import annotations

from collections import OrderedDict
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Dict, Optional, Tuple
from urllib.parse import parse_qs, quote, urlparse
import urllib.request

from PIL import Image, ImageSequence

TARGET_MAX = 320
DISK_CACHE_DIR = os.path.join(tempfile.gettempdir(), "KrakenStats_media_cache")
MAX_DISK_CACHE_BYTES = 150 * 1024 * 1024  # 150 MB
MAX_MEM_CACHE_BYTES = 32 * 1024 * 1024    # 32 MB
_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def find_ffmpeg() -> Optional[str]:
    p = shutil.which("ffmpeg")
    if p and os.path.exists(p):
        return p
    for cand in (r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"):
        if os.path.exists(cand):
            return cand
    return None


def _url_hash(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8", "ignore")).hexdigest()


def _ensure_cache_dir() -> str:
    os.makedirs(DISK_CACHE_DIR, exist_ok=True)
    return DISK_CACHE_DIR


def _prune_disk_cache() -> None:
    try:
        entries = []
        total = 0
        for name in os.listdir(DISK_CACHE_DIR):
            fp = os.path.join(DISK_CACHE_DIR, name)
            if not os.path.isfile(fp):
                continue
            st = os.stat(fp)
            entries.append((st.st_mtime, st.st_size, fp))
            total += st.st_size
        if total <= MAX_DISK_CACHE_BYTES:
            return
        entries.sort(key=lambda x: x[0])  # oldest first
        for _mtime, sz, fp in entries:
            if total <= int(MAX_DISK_CACHE_BYTES * 0.75):
                break
            try:
                os.remove(fp)
                total -= sz
            except OSError:
                pass
    except Exception:
        pass


# ---------------------------------------------------------------------------
# In-memory LRU cache for static images & animated GIFs/WebPs
# ---------------------------------------------------------------------------

_mem_lock = threading.Lock()
_mem_cache: "OrderedDict[str, Tuple[bytes, str]]" = OrderedDict()
_mem_bytes = 0


def _mem_get(key: str) -> Optional[Tuple[bytes, str]]:
    with _mem_lock:
        val = _mem_cache.get(key)
        if val is not None:
            _mem_cache.move_to_end(key)
        return val


def _mem_put(key: str, data: bytes, ctype: str) -> None:
    global _mem_bytes
    if len(data) > 8 * 1024 * 1024:
        return
    with _mem_lock:
        old = _mem_cache.pop(key, None)
        if old is not None:
            _mem_bytes -= len(old[0])
        _mem_cache[key] = (data, ctype)
        _mem_bytes += len(data)
        while _mem_bytes > MAX_MEM_CACHE_BYTES and _mem_cache:
            _k, (old_data, _ct) = _mem_cache.popitem(last=False)
            _mem_bytes -= len(old_data)


# ---------------------------------------------------------------------------
# Image & Animated GIF Downscaling
# ---------------------------------------------------------------------------

def _downscale_gif_ffmpeg(data: bytes) -> Optional[Tuple[bytes, str]]:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None
    cache_dir = _ensure_cache_dir()
    h = hashlib.sha1(data[:2048] + str(len(data)).encode()).hexdigest()[:16]
    tmp_in = os.path.join(cache_dir, f"_gif_in_{h}_{threading.get_ident()}.gif")
    tmp_out = os.path.join(cache_dir, f"_gif_out_{h}_{threading.get_ident()}.webp")
    try:
        with open(tmp_in, "wb") as f:
            f.write(data)
        cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", tmp_in,
            "-vf", f"scale={TARGET_MAX}:{TARGET_MAX}:force_original_aspect_ratio=decrease:flags=fast_bilinear,fps=24",
            "-c:v", "libwebp_anim",
            "-lossless", "0",
            "-q:v", "74",
            "-compression_level", "1",
            "-loop", "0",
            "-an",
            tmp_out,
        ]
        res = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            creationflags=_CREATE_NO_WINDOW,
        )
        if res.returncode == 0 and os.path.exists(tmp_out) and os.path.getsize(tmp_out) > 100:
            with open(tmp_out, "rb") as f:
                return f.read(), "image/webp"
    except Exception:
        pass
    finally:
        for p in (tmp_in, tmp_out):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass
    return None


def _downscale_gif_pillow(data: bytes) -> Optional[Tuple[bytes, str]]:
    try:
        img = Image.open(io.BytesIO(data))
        w, h = img.size
        if max(w, h) <= 360 and len(data) <= 180 * 1024:
            return data, "image/gif"
        frames = []
        durations = []
        for fr in ImageSequence.Iterator(img):
            cp = fr.convert("RGBA")
            cp.thumbnail((TARGET_MAX, TARGET_MAX), Image.BILINEAR)
            frames.append(cp.convert("P", palette=Image.ADAPTIVE, colors=128))
            durations.append(int(fr.info.get("duration", img.info.get("duration", 40))))
        if not frames:
            return None
        out = io.BytesIO()
        frames[0].save(
            out,
            format="GIF",
            save_all=True,
            append_images=frames[1:],
            duration=durations,
            loop=int(img.info.get("loop", 0)),
            disposal=2,
            optimize=False,
        )
        return out.getvalue(), "image/gif"
    except Exception:
        return None


def downscale_image_bytes(
    data: bytes,
    content_type: str = "",
    url: str = "",
) -> Tuple[bytes, str]:
    """Locally downscale large static images (JPEG/PNG/WebP) and animated GIFs to <=320x320."""
    if not data:
        return data, content_type or "application/octet-stream"

    key = _url_hash(url) if url else ""
    if key:
        cached = _mem_get(key)
        if cached is not None:
            return cached

    ct = (content_type or "").split(";", 1)[0].strip().lower()
    is_gif = (
        ct == "image/gif"
        or data[:6] in (b"GIF87a", b"GIF89a")
        or urlparse(url).path.lower().endswith(".gif")
    )

    result: Optional[Tuple[bytes, str]] = None

    if is_gif:
        if len(data) <= 120 * 1024:
            try:
                with Image.open(io.BytesIO(data)) as im:
                    if max(im.size) <= 360:
                        result = (data, "image/gif")
            except Exception:
                pass
        if result is None:
            result = _downscale_gif_ffmpeg(data) or _downscale_gif_pillow(data)
    else:
        if len(data) <= 32 * 1024:
            result = (data, ct or "image/jpeg")
        else:
            try:
                with Image.open(io.BytesIO(data)) as im:
                    if max(im.size) <= 340 and len(data) <= 128 * 1024:
                        result = (data, ct or "image/jpeg")
                    else:
                        has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
                        work = im.convert("RGBA" if has_alpha else "RGB")
                        work.thumbnail((TARGET_MAX, TARGET_MAX), Image.BILINEAR)
                        buf = io.BytesIO()
                        if has_alpha:
                            work.save(buf, format="PNG", optimize=False, compress_level=3)
                            result = (buf.getvalue(), "image/png")
                        else:
                            work.save(buf, format="JPEG", quality=86, optimize=False)
                            result = (buf.getvalue(), "image/jpeg")
            except Exception:
                result = None

    if result is None:
        result = (data, ct or "image/jpeg")

    if key and len(result[0]) < max(len(data), 1) * 1.1:
        _mem_put(key, result[0], result[1])
    return result


# ---------------------------------------------------------------------------
# Local HTTP Video Downscaling Proxy (ffmpeg NVENC / libx264 + HTTP Range 206)
# ---------------------------------------------------------------------------

class _ProxyState:
    def __init__(self) -> None:
        self.ffmpeg = find_ffmpeg()
        self.locks_guard = threading.Lock()
        self.url_locks: Dict[str, threading.Lock] = {}
        self.nvenc_ok: Optional[bool] = None  # lazily tested on first transcode
        _ensure_cache_dir()

    def get_lock(self, key: str) -> threading.Lock:
        with self.locks_guard:
            lk = self.url_locks.get(key)
            if lk is None:
                lk = threading.Lock()
                self.url_locks[key] = lk
            return lk

    def get_or_transcode(self, url: str) -> Optional[str]:
        if not self.ffmpeg:
            return None
        key = _url_hash(url)
        out_path = os.path.join(DISK_CACHE_DIR, f"vid_{key}.mp4")
        if os.path.exists(out_path) and os.path.getsize(out_path) > 1024:
            try:
                os.utime(out_path, None)
            except OSError:
                pass
            return out_path

        lk = self.get_lock(key)
        with lk:
            if os.path.exists(out_path) and os.path.getsize(out_path) > 1024:
                return out_path

            _ensure_cache_dir()
            tmp_path = out_path + f".{threading.get_ident()}.tmp.mp4"
            vf = (
                f"scale={TARGET_MAX}:{TARGET_MAX}:force_original_aspect_ratio=decrease:flags=fast_bilinear,"
                "pad=ceil(iw/2)*2:ceil(ih/2)*2,fps=30"
            )

            encoders = []
            if self.nvenc_ok is not False:
                encoders.append(("nvenc", ["-c:v", "h264_nvenc", "-preset", "p1", "-cq", "28", "-pix_fmt", "yuv420p"]))
            encoders.append(("x264", ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p"]))

            for label, vargs in encoders:
                try:
                    cmd = [
                        self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-i", url,
                        "-vf", vf,
                        *vargs,
                        "-an",
                        "-movflags", "+faststart",
                        tmp_path,
                    ]
                    res = subprocess.run(
                        cmd,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=25,
                        creationflags=_CREATE_NO_WINDOW,
                    )
                    if res.returncode == 0 and os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 1024:
                        if label == "nvenc":
                            self.nvenc_ok = True
                        os.replace(tmp_path, out_path)
                        _prune_disk_cache()
                        return out_path
                    if label == "nvenc":
                        self.nvenc_ok = False
                except Exception:
                    if label == "nvenc":
                        self.nvenc_ok = False
                finally:
                    if os.path.exists(tmp_path):
                        try:
                            os.remove(tmp_path)
                        except OSError:
                            pass
        return None


def _make_handler(state: _ProxyState):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):  # noqa: A002
            return

        def _send_cors(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Range")
            self.send_header("Access-Control-Expose-Headers", "Content-Range, Content-Length, Accept-Ranges")

        def do_OPTIONS(self):
            self.send_response(204)
            self._send_cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_HEAD(self):
            self._serve(head_only=True)

        def do_GET(self):
            self._serve(head_only=False)

        def _serve(self, head_only: bool) -> None:
            parsed = urlparse(self.path)
            if parsed.path != "/video":
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            qs = parse_qs(parsed.query)
            target = (qs.get("url") or [""])[0]
            if not target.startswith(("http://", "https://")):
                self.send_response(400)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            mp4_path = state.get_or_transcode(target)
            if mp4_path is None:
                # Transparent redirect/fallback to original URL
                self.send_response(302)
                self._send_cors()
                self.send_header("Location", target)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            try:
                total = os.path.getsize(mp4_path)
                range_hdr = self.headers.get("Range")
                start, end = 0, total - 1
                status = 200

                if range_hdr and range_hdr.startswith("bytes="):
                    spec = range_hdr[6:].split(",", 1)[0].strip()
                    p0, p1 = spec.split("-", 1)
                    if p0:
                        start = max(0, min(total - 1, int(p0)))
                    if p1:
                        end = max(start, min(total - 1, int(p1)))
                    elif not p0 and p1:
                        pass
                    status = 206

                length = end - start + 1
                self.send_response(status)
                self._send_cors()
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Accept-Ranges", "bytes")
                if status == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                self.send_header("Content-Length", str(length))
                self.end_headers()

                if head_only:
                    return

                with open(mp4_path, "rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = f.read(min(65536, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            except Exception:
                try:
                    self.send_response(500)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                except Exception:
                    pass

    return Handler


class LocalMediaProxy:
    """Loopback HTTP proxy that serves locally transcoded 320x320 MP4 videos with Range support."""

    def __init__(self) -> None:
        self._state = _ProxyState()
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.base_url: str = ""

    def start(self) -> bool:
        if self._server is not None:
            return True
        if not self._state.ffmpeg:
            return False
        try:
            handler = _make_handler(self._state)
            self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            self._server.daemon_threads = True
            port = self._server.server_address[1]
            self.base_url = f"http://127.0.0.1:{port}"
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
            self._thread.start()
            return True
        except Exception:
            self.close()
            return False

    def video_url(self, original_url: str) -> str:
        if not self.base_url:
            return original_url
        return f"{self.base_url}/video?url={quote(original_url, safe='')}"

    def is_proxy_url(self, url: str) -> bool:
        return bool(self.base_url and url.startswith(self.base_url))

    def close(self) -> None:
        srv = self._server
        self._server = None
        self.base_url = ""
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        self._thread = None
