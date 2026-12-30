"""Local 320x320 media downscaler (images, animated GIFs -> WebP, and cookie-authenticated MP4 video cache)."""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageSequence

TARGET_MAX = 320
DISK_CACHE_DIR = os.path.join(tempfile.gettempdir(), "KrakenStats_media_cache")
MAX_DISK_CACHE_BYTES = 150 * 1024 * 1024  # 150 MB
MAX_MEM_CACHE_BYTES = 12 * 1024 * 1024    # 12 MB (ample for 320x320 images)
MAX_TRANSCODE_SOURCE_BYTES = 150 * 1024 * 1024  # 150 MB: skip full transcode for huge videos
MAX_KRAKEN_GIF_BYTES = 20 * 1024 * 1024         # 20 MB: safely below Kraken Z 24 MB LCD limit
FAILED_TTL_SEC = 120.0
_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
_BELOW_NORMAL_PRIORITY_CLASS = 0x00004000 if sys.platform == "win32" else 0
_FFMPEG_FLAGS = _CREATE_NO_WINDOW | _BELOW_NORMAL_PRIORITY_CLASS

_CUVID_DECODERS = {
    "h264": "h264_cuvid",
    "hevc": "hevc_cuvid",
    "vp9": "vp9_cuvid",
    "av1": "av1_cuvid",
    "vp8": "vp8_cuvid",
    "mpeg4": "mpeg4_cuvid",
}
_PASSTHROUGH_CODECS = ("h264", "vp8", "vp9", "av1")


def find_ffmpeg() -> Optional[str]:
    p = shutil.which("ffmpeg")
    if p and os.path.exists(p):
        return p
    for cand in (r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"):
        if os.path.exists(cand):
            return cand
    return None


def find_ffprobe() -> Optional[str]:
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        sibling = os.path.join(os.path.dirname(ffmpeg), "ffprobe.exe" if sys.platform == "win32" else "ffprobe")
        if os.path.exists(sibling):
            return sibling
    p = shutil.which("ffprobe")
    if p and os.path.exists(p):
        return p
    for cand in (r"C:\ffmpeg\bin\ffprobe.exe", r"C:\Program Files\ffmpeg\bin\ffprobe.exe"):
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
            "-threads", "2",
            "-filter_threads", "1",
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
            creationflags=_FFMPEG_FLAGS,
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


def _make_ambient_preview(frame_rgb: Image.Image) -> Image.Image:
    """Create a 320x320 borderless blurred preview matching the slideshow triptych style."""
    if frame_rgb.size == (TARGET_MAX, TARGET_MAX):
        return frame_rgb.copy()
    bg = ImageOps.fit(frame_rgb, (TARGET_MAX, TARGET_MAX), method=Image.BILINEAR)
    bg = bg.filter(ImageFilter.GaussianBlur(radius=8))
    bg = ImageEnhance.Brightness(bg).enhance(0.8)
    fg = frame_rgb.copy()
    fg.thumbnail((TARGET_MAX, TARGET_MAX), Image.BILINEAR)
    bg.paste(fg, ((TARGET_MAX - fg.width) // 2, (TARGET_MAX - fg.height) // 2))
    return bg


def prepare_kraken_gif(
    data: bytes,
    url: str = "",
    orientation_deg: int = 0,
    source_kind: str = "gif",
) -> Optional[Tuple[bytes, Image.Image]]:
    """Prepare a native Kraken Z 320x320 animated GIF89a (<=20 MB, disk-cached) + studio preview image.

    Renders rectangular media with a borderless blurred ambient fill matching the slideshow layout.
    Supports both raw animated ``.gif`` bytes and short ``isGifVideo`` MP4 clips.
    """
    if not data:
        return None

    is_raw_gif = source_kind != "video" and data[:6] in (b"GIF87a", b"GIF89a")
    src_size = (0, 0)
    is_interlaced = False
    preview_img: Optional[Image.Image] = None

    if is_raw_gif:
        try:
            with Image.open(io.BytesIO(data)) as im:
                try:
                    im.seek(1)  # confirm animated (>= 2 frames)
                except EOFError:
                    return None  # static 1-frame GIF -> let RGB0 display it cleanly
                im.seek(0)
                src_size = im.size
                is_interlaced = bool(im.info.get("interlace"))
                preview_img = _make_ambient_preview(im.convert("RGB"))
        except Exception:
            return None

    deg = int(orientation_deg) % 360
    cache_path = (
        os.path.join(DISK_CACHE_DIR, f"kgif2_{_url_hash(f'{url}|{deg}')}.gif")
        if url
        else ""
    )
    if cache_path and os.path.exists(cache_path):
        try:
            sz = os.path.getsize(cache_path)
            if 1024 < sz <= MAX_KRAKEN_GIF_BYTES:
                os.utime(cache_path, None)
                with open(cache_path, "rb") as f:
                    cached_bytes = f.read()
                if preview_img is None:
                    with Image.open(io.BytesIO(cached_bytes)) as cm:
                        preview_img = _make_ambient_preview(cm.convert("RGB"))
                return cached_bytes, preview_img
        except Exception:
            pass

    # Fast-path: already 320x320, unrotated, non-interlaced, looping GIF89a within size limit
    if (
        is_raw_gif
        and preview_img is not None
        and src_size == (TARGET_MAX, TARGET_MAX)
        and deg == 0
        and len(data) <= MAX_KRAKEN_GIF_BYTES
        and not is_interlaced
        and data[:6] == b"GIF89a"
        and b"NETSCAPE2.0" in data
    ):
        return data, preview_img

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None

    if deg == 90:
        rot = ",transpose=1"
    elif deg == 180:
        rot = ",hflip,vflip"
    elif deg == 270:
        rot = ",transpose=2"
    else:
        rot = ""

    _ensure_cache_dir()
    tid = threading.get_ident()
    h = hashlib.sha1(data[:2048] + str(len(data)).encode()).hexdigest()[:16]
    in_ext = ".gif" if is_raw_gif else ".mp4"
    tmp_in = os.path.join(DISK_CACHE_DIR, f"_kgif_in_{h}_{tid}{in_ext}")
    tmp_out = os.path.join(DISK_CACHE_DIR, f"_kgif_out_{h}_{tid}.gif")

    passes = [
        (
            "[0:v]split=2[bg][fg];"
            f"[bg]scale={TARGET_MAX}:{TARGET_MAX}:force_original_aspect_ratio=increase:flags=fast_bilinear,"
            f"crop={TARGET_MAX}:{TARGET_MAX},format=rgb24,boxblur=10:2,"
            "lutrgb=r=val*0.8:g=val*0.8:b=val*0.8[bgf];"
            f"[fg]scale={TARGET_MAX}:{TARGET_MAX}:force_original_aspect_ratio=decrease:flags=fast_bilinear[fgf];"
            f"[bgf][fgf]overlay=(W-w)/2:(H-h)/2{rot},split[s0][s1];"
            "[s0]palettegen=max_colors=192:reserve_transparent=0[p];"
            "[s1][p]paletteuse=dither=bayer:bayer_scale=3"
        ),
        (
            "[0:v]fps=15,split=2[bg][fg];"
            f"[bg]scale={TARGET_MAX}:{TARGET_MAX}:force_original_aspect_ratio=increase:flags=fast_bilinear,"
            f"crop={TARGET_MAX}:{TARGET_MAX},format=rgb24,boxblur=10:2,"
            "lutrgb=r=val*0.8:g=val*0.8:b=val*0.8[bgf];"
            f"[fg]scale={TARGET_MAX}:{TARGET_MAX}:force_original_aspect_ratio=decrease:flags=fast_bilinear[fgf];"
            f"[bgf][fgf]overlay=(W-w)/2:(H-h)/2{rot},split[s0][s1];"
            "[s0]palettegen=max_colors=96:reserve_transparent=0[p];"
            "[s1][p]paletteuse=dither=bayer:bayer_scale=3"
        ),
    ]

    try:
        with open(tmp_in, "wb") as f:
            f.write(data)
        for fc in passes:
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-threads", "2",
                "-filter_threads", "1",
                "-filter_complex_threads", "1",
                "-i", tmp_in,
            ]
            if not is_raw_gif:
                cmd += ["-t", "25", "-an"]
            cmd += [
                "-filter_complex", fc,
                "-loop", "0",
                tmp_out,
            ]
            res = subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
                creationflags=_FFMPEG_FLAGS,
            )
            if res.returncode == 0 and os.path.exists(tmp_out):
                sz = os.path.getsize(tmp_out)
                if 1024 < sz <= MAX_KRAKEN_GIF_BYTES:
                    with open(tmp_out, "rb") as f:
                        out_bytes = f.read()
                    if preview_img is None:
                        with Image.open(io.BytesIO(out_bytes)) as om:
                            preview_img = _make_ambient_preview(om.convert("RGB"))
                    if cache_path:
                        try:
                            os.replace(tmp_out, cache_path)
                            _prune_disk_cache()
                        except OSError:
                            pass
                    return out_bytes, preview_img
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


# ---------------------------------------------------------------------------
# Cookie-Authenticated Same-Origin Video Downscaler (ffmpeg NVENC / libx264)
# ---------------------------------------------------------------------------

def read_mp4_range(
    mp4_path: str,
    range_header: Optional[str],
    max_chunk: int = 2 * 1024 * 1024,
) -> Tuple[int, Dict[str, str], bytes]:
    """Read full or HTTP Range slice of a cached MP4 for same-origin Playwright route.fulfill()."""
    total = os.path.getsize(mp4_path)
    start, end = 0, total - 1
    status = 200

    if range_header and range_header.lower().startswith("bytes="):
        spec = range_header[6:].split(",", 1)[0].strip()
        if "-" in spec:
            p0, p1 = spec.split("-", 1)
            p0, p1 = p0.strip(), p1.strip()
            if p0 and p1:
                start = max(0, min(total - 1, int(p0)))
                end = max(start, min(total - 1, int(p1)))
            elif p0:
                start = max(0, min(total - 1, int(p0)))
                end = min(total - 1, start + max_chunk - 1)
            elif p1:
                suffix = max(1, int(p1))
                start = max(0, total - suffix)
                end = total - 1
            status = 206

    length = max(0, end - start + 1)
    with open(mp4_path, "rb") as f:
        f.seek(start)
        body = f.read(length)

    headers: Dict[str, str] = {
        "Content-Type": "video/mp4",
        "Accept-Ranges": "bytes",
        "Content-Length": str(len(body)),
        "Cache-Control": "no-store",
    }
    if status == 206:
        actual_end = start + len(body) - 1 if body else start
        headers["Content-Range"] = f"bytes {start}-{actual_end}/{total}"
    return status, headers, body


class VideoDownscaler:
    """Locally transcodes authenticated videos to cached <=320x320 MP4 (CUVID+NVENC -> CPU1+NVENC -> CPU1+x264)."""

    def __init__(self) -> None:
        self.ffmpeg = find_ffmpeg()
        self.ffprobe = find_ffprobe()
        self._guard = threading.Lock()
        self._url_locks: Dict[str, threading.Lock] = {}
        self._failed: Dict[str, float] = {}
        self._passthrough: Set[str] = set()
        self.cuvid_ok: Optional[bool] = None
        self.nvenc_ok: Optional[bool] = None
        _ensure_cache_dir()

    def _get_lock(self, key: str) -> threading.Lock:
        with self._guard:
            lk = self._url_locks.get(key)
            if lk is None:
                lk = threading.Lock()
                self._url_locks[key] = lk
            return lk

    def _probe_video(self, url: str, hdr_arg: str) -> Optional[Tuple[str, int, int, int, int]]:
        """Return (codec_name, width, height, rotation_deg, file_size_bytes) via ffprobe, or None on error."""
        if not self.ffprobe:
            return None
        try:
            cmd: List[str] = [
                self.ffprobe,
                "-v", "error",
            ]
            if hdr_arg and url.startswith(("http://", "https://")):
                cmd += ["-headers", hdr_arg]
            cmd += [
                "-select_streams", "v:0",
                "-show_entries", "stream=codec_name,width,height:stream_side_data=rotation:format=size",
                "-of", "json",
                url,
            ]
            res = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=6,
                creationflags=_FFMPEG_FLAGS,
            )
            if res.returncode != 0 or not res.stdout:
                return None
            payload = json.loads(res.stdout.decode("utf-8", "ignore"))
            streams = payload.get("streams") or []
            if not streams:
                return None
            st = streams[0]
            codec = str(st.get("codec_name") or "").strip().lower()
            width = int(st.get("width") or 0)
            height = int(st.get("height") or 0)
            rotation = 0
            for sd in st.get("side_data_list") or []:
                if "rotation" in sd:
                    try:
                        rotation = int(round(float(sd["rotation"])))
                    except Exception:
                        rotation = 0
                    break
            file_size = 0
            try:
                file_size = int((payload.get("format") or {}).get("size") or 0)
            except Exception:
                file_size = 0
            return codec, width, height, rotation, file_size
        except Exception:
            return None

    def get_or_transcode(
        self,
        url: str,
        cookie_header: str = "",
        referer: str = "",
    ) -> Optional[str]:
        if not self.ffmpeg or not url:
            return None

        key = _url_hash(url)
        out_path = os.path.join(DISK_CACHE_DIR, f"vid_{key}.mp4")
        if os.path.exists(out_path) and os.path.getsize(out_path) > 1024:
            try:
                os.utime(out_path, None)
            except OSError:
                pass
            return out_path

        with self._guard:
            if key in self._passthrough:
                return None
            failed_at = self._failed.get(key)
            if failed_at is not None and (time.monotonic() - failed_at) < FAILED_TTL_SEC:
                return None

        lk = self._get_lock(key)
        with lk:
            if os.path.exists(out_path) and os.path.getsize(out_path) > 1024:
                return out_path
            with self._guard:
                if key in self._passthrough:
                    return None

            _ensure_cache_dir()
            tmp_path = out_path + f".{threading.get_ident()}.tmp.mp4"
            vf = (
                f"scale={TARGET_MAX}:{TARGET_MAX}:force_original_aspect_ratio=decrease:flags=fast_bilinear,"
                "pad=ceil(iw/2)*2:ceil(ih/2)*2,fps=30"
            )

            hdr_lines = []
            if cookie_header:
                hdr_lines.append(f"Cookie: {cookie_header}")
            if referer:
                hdr_lines.append(f"Referer: {referer}")
            hdr_arg = ("\r\n".join(hdr_lines) + "\r\n") if hdr_lines else ""
            is_http = bool(hdr_arg and url.startswith(("http://", "https://")))

            probe = self._probe_video(url, hdr_arg)
            codec = ""
            tw = 0
            th = 0
            rotation = 0
            if probe is not None:
                codec, w, h, rotation, file_size = probe
                if file_size > MAX_TRANSCODE_SOURCE_BYTES:
                    with self._guard:
                        self._passthrough.add(key)
                    return None
                if w > 0 and h > 0:
                    if max(w, h) <= 340 and codec in _PASSTHROUGH_CODECS:
                        with self._guard:
                            self._passthrough.add(key)
                        return None
                    scale = min(TARGET_MAX / w, TARGET_MAX / h)
                    tw = max(2, int(round(w * scale)) & ~1)
                    th = max(2, int(round(h * scale)) & ~1)

            pipelines: List[Tuple[str, List[str]]] = []

            # 1) Pure hardware NVDEC CUVID decode + ASIC -resize -> h264_nvenc (near-zero CPU!)
            if (
                self.cuvid_ok is not False
                and self.nvenc_ok is not False
                and codec in _CUVID_DECODERS
                and (abs(rotation) % 180 == 0)
                and tw >= 2
                and th >= 2
            ):
                cmd_cuvid = [
                    self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-threads", "1",
                ]
                if is_http:
                    cmd_cuvid += ["-headers", hdr_arg]
                cmd_cuvid += [
                    "-c:v", _CUVID_DECODERS[codec], "-resize", f"{tw}x{th}",
                    "-i", url,
                    "-r", "30", "-threads", "1",
                    "-c:v", "h264_nvenc", "-preset", "p1", "-cq", "28", "-pix_fmt", "nv12",
                    "-an", "-movflags", "+faststart",
                    tmp_path,
                ]
                pipelines.append(("cuvid_nvenc", cmd_cuvid))

            # 2) Strict single-thread CPU decode/scale + NVENC (handles rotated or non-CUVID sources)
            if self.nvenc_ok is not False:
                cmd_cpu_nvenc = [
                    self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1",
                ]
                if is_http:
                    cmd_cpu_nvenc += ["-headers", hdr_arg]
                cmd_cpu_nvenc += [
                    "-i", url,
                    "-vf", vf, "-threads", "1",
                    "-c:v", "h264_nvenc", "-preset", "p1", "-cq", "28", "-pix_fmt", "yuv420p",
                    "-an", "-movflags", "+faststart",
                    tmp_path,
                ]
                pipelines.append(("cpu1_nvenc", cmd_cpu_nvenc))

            # 3) Universal single-thread libx264 fallback
            cmd_x264 = [
                self.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-threads", "1", "-filter_threads", "1", "-filter_complex_threads", "1",
            ]
            if is_http:
                cmd_x264 += ["-headers", hdr_arg]
            cmd_x264 += [
                "-i", url,
                "-vf", vf, "-threads", "1",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p",
                "-an", "-movflags", "+faststart",
                tmp_path,
            ]
            pipelines.append(("cpu1_x264", cmd_x264))

            for label, cmd in pipelines:
                try:
                    res = subprocess.run(
                        cmd,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=60,
                        creationflags=_FFMPEG_FLAGS,
                    )
                    if res.returncode == 0 and os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 1024:
                        if label in ("cuvid_nvenc", "cpu1_nvenc"):
                            self.nvenc_ok = True
                        os.replace(tmp_path, out_path)
                        _prune_disk_cache()
                        with self._guard:
                            self._failed.pop(key, None)
                        return out_path
                    if label == "cpu1_nvenc":
                        self.nvenc_ok = False
                except Exception:
                    if label == "cpu1_nvenc":
                        self.nvenc_ok = False
                finally:
                    if os.path.exists(tmp_path):
                        try:
                            os.remove(tmp_path)
                        except OSError:
                            pass

            with self._guard:
                self._failed[key] = time.monotonic()
        return None
