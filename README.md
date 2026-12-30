# Kraken Stats

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D4?style=flat-square&logo=windows)](https://github.com/roflankaban/KrakenStats)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Hardware](https://img.shields.io/badge/LCD-NZXT%20Kraken%20Z%20320%C3%97320-6D4AFF?style=flat-square)](https://nzxt.com/)
[![Design](https://img.shields.io/badge/Style-Material%203%20Expressive-B4A7FF?style=flat-square)](https://m3.material.io/)
[![License](https://img.shields.io/badge/License-MIT-34C759?style=flat-square)](LICENSE)

A lightweight, high-performance Windows desktop studio and circular **320×320 LCD** controller for **NZXT Kraken Z** AIO coolers (Z53, Z63, Z73 — `VID 0x1E71`, `PID 0x3008`), crafted in **Material 3 Expressive** style without NZXT CAM.

![Kraken Stats Studio](docs/studio_preview.png)

![Kraken Z Circular LCD Layouts](docs/lcd_showcase.png)

## Features

- **Material 3 Expressive Desktop Studio**
  - Custom 2× supersampled Tkinter + PIL/Canvas widget kit (`M3Card`, `M3SegmentedBar`, `M3Slider`, `M3MetricChip`, `M3Sparkline`, `M3Switch`, `M3Stepper`, `M3BadgePill`, `M3StatusPill`).
  - Variable `Roboto.ttf` typography, DPI-aware scaling, Windows 11 DWM rounded corners, Taskbar/Alt-Tab integration, single-instance wake event, system tray, and optional Windows autorun.
  - **5 live tonal dark themes**: *Iris*, *Mint*, *Coral*, *Amber*, and *Cobalt*.
  - **Hardware LCD brightness control (`0–100%`)** with `M3Slider` (under the live preview on every tab) and `0% / 25% / 50% / 75% / 100%` presets.
- **Circular 320×320 LCD Layouts (Wear OS / M3 Expressive)**
  - Supports `Expressive` and `Minimal` styles with hardware rotation (`0° / 90° / 180° / 270°`):
    - **1 metric**: full 270° radial dial.
    - **2 metrics**: split hemispheres with curved 132° arcs.
    - **3 metrics**: 2 circular pods + bottom stadium pill with 104° arcs.
    - **4+ metrics**: 4-quadrant circular complications (`4 × 74°`) with center hub (`+N` indicator).
    - **Carousel**: cycling full-screen metric slides with M3 progress indicators.
    - **Clock**: crisp circular dial with animated seconds arc.
- **Fast Flicker-Free Web Mode (Playwright + CDP)**
  - Custom `FastKrakenLCD` double-buffered WinUSB bulk uploader (ping-pong buckets `0/1`, lossless RGB0 `mode 0x02`, separate 20-byte header writes, filtered HID acknowledgements) reaching **~13–17 FPS** — the practical flicker-free ceiling of the Kraken Z (`0x3008`) controller.
  - Keeps live JavaScript / Socket.IO pages open without reloading on every frame.
  - Frame rate presets: **`Max` | `15` | `5` | `1` FPS**.
- **Native Animated GIF Playback (`mode 0x01`)**
  - Automatically detects animated `.gif` media (including blob-preloaded images and short silent `isGifVideo` MP4 loops), converts them once into Kraken-compatible `320×320` GIF89a (`<= 20 MB`, disk-cached), and uploads them directly into the pump's memory so the Kraken MCU plays them at **full 24–60 FPS with ~0% PC CPU**.
  - **Borderless blurred ambient fill**: rectangular GIFs fill the circular screen with a `brightness(0.8) blur(10px)` cover backdrop behind the sharp centered image — no black letterbox bars.
  - Seamlessly resets buckets and returns to lossless RGB0 when switching back to videos, static images, or metrics.
- **Local `320p` GPU Media Downscaler (`ffmpeg` / `ffprobe`)**
  - Downscales images (Pillow), animated GIFs (animated WebP via `libwebp_anim`), and authenticated videos via a 3-tier low-CPU pipeline: **NVIDIA `CUVID` hardware decode + ASIC `-resize` + `h264_nvenc`** → single-thread CPU + NVENC → single-thread `libx264` fallback.
  - Runs at `BELOW_NORMAL_PRIORITY_CLASS` with thread caps to prevent CPU spikes at video start.
  - Fulfilled same-origin via Playwright `route.fulfill()` with HTTP `206 Partial Content` and session cookies, cached up to 150 MB in `%TEMP%\KrakenStats_media_cache`.
  - Instant passthrough for already-small videos (`<= 340 px`) and huge videos (`> 150 MB`) so Chrome plays them immediately using GPU hardware decoding.
- **Self-Resource Monitor & Background Efficiency**
  - Live `CPU% · RAM MB` readout across `KrakenStats.exe` and all child processes (`node.exe`, headless `chrome.exe`, `ffmpeg.exe`).
  - Adaptive static-frame backoff in Web mode (`0.04s → 0.12s → 0.35s`) eliminates idle screenshot spin with zero FPS loss on moving video.
  - Slim headless Chrome flags (`--renderer-process-limit=1`, disabled crashpad/site-isolation/extensions, capped JS & GPU caches) cutting Web-mode RAM by ~125 MB.
  - Selective sensor polling (`needed_keys`), paused hidden UI/preview/telemetry loops, and Win32 working-set trimming when minimized to the system tray.

## Requirements

- **Windows 10 / 11** (x64)
- **NZXT Kraken Z** (`VID 0x1E71`, `PID 0x3008` — Z53, Z63, or Z73)
  - Make sure **NZXT CAM** is completely closed so it does not hold the USB handle.
  - For fast WinUSB bulk transfers, the bulk interface should use the WinUSB driver (standard with `liquidctl` / Zadig setups).
- **Python 3.10+** (when running from source)
- **Google Chrome or Microsoft Edge** (used by Playwright in Web mode)
- **Optional:** `ffmpeg` and `ffprobe` in `PATH` (or `C:\ffmpeg\bin\`) for local `320p` GPU downscaling and native animated GIF conversion.

## Project Structure

```text
KrakenStats/
├── kraken_z_stats_app.py   # Desktop Studio UI, tray, autorun, foreground wake, resource monitor
├── engine.py               # Telemetry (psutil/NVML/liquidctl), FastKrakenLCD, WebCaptureWorker, StatsEngine
├── lcd_renderer.py         # 2× supersampled Wear OS / M3 Expressive 320×320 circular LCD renderers
├── m3_theme.py             # Material 3 Expressive tonal roles, 5 live themes, Roboto.ttf loader
├── m3_widgets.py           # Custom high-DPI PIL-backed Tkinter widgets (incl. M3Slider)
├── media_downscaler.py     # Local 320p CUVID/NVENC downscaler & blurred-fill native GIF builder
├── fonts/Roboto.ttf        # Variable Roboto font (Apache 2.0)
├── docs/                   # Showcase visuals
├── build_exe.ps1           # PyInstaller build script
└── requirements.txt        # Python dependencies
```

## Run from Source

```powershell
pip install -r requirements.txt
python kraken_z_stats_app.py
```

Pass `--minimized` to start directly in the system tray. Settings are stored in `%APPDATA%\KrakenStats\settings.json`.

## Build Standalone Executable

```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

Output: `_dist_build\KrakenStats\KrakenStats.exe`.

## Notes on Kraken Z Framerate

- The Kraken Z (`0x3008`) hardware controller does **not** support the compressed `Q565` or `RGB565` (`mode 0x06`) streaming protocols introduced on the newer Kraken 2023 / Elite (`firmware 2.x`).
- Uncompressed **RGB0 (`mode 0x02`)** is therefore the flicker-free streaming ceiling (~**13–17 FPS**) for live web pages and long videos.
- Rapidly switching single-frame GIF buckets (`mode 0x01`) causes firmware white-flash blanking, so `mode 0x01` is intentionally used only for **one-shot native animated GIF uploads**, where the pump MCU handles full-speed playback smoothly on its own.

## Credits

- [liquidctl](https://github.com/liquidctl/liquidctl) for NZXT Kraken Z3 USB protocol documentation.
- [Google Roboto](https://fonts.google.com/specimen/Roboto) variable font (Apache License 2.0).

## License

Released under the [MIT License](LICENSE).

---

<details>
<summary>🇺🇦 Короткий опис українською</summary>

**Kraken Stats** — легка десктопна студія та контролер круглого дисплея **NZXT Kraken Z (320×320)** у стилі **Material 3 Expressive** (без NZXT CAM).

- **Студія Material 3 Expressive**: 5 живих тем (*Ірис*, *М'ята*, *Корал*, *Бурштин*, *Кобальт*), регулювання яскравості (`0–100%`, `M3Slider` + пресети), поворот `0°/90°/180°/270°`, системний трей, автозапуск Windows та живий моніторинг власних CPU/RAM.
- **Круглий LCD (320×320)**: макети для 1, 2, 3, 4+ метрик, карусель і годинник (`Expressive` / `Мінімал`).
- **Швидкий веб-режим**: двобуферний WinUSB **RGB0 (`~13–17 FPS`)** без блимання, живі JS/Socket.IO сторінки, вибір `Макс | 15 | 5 | 1` FPS.
- **Нативні анімовані GIF (`mode 0x01`)**: автоматична конвертація в `320×320` (`<= 20 МБ`) з розмитим фоном без чорних смуг — помпа крутить їх сама на **24–60 FPS із ~0% CPU**.
- **Локальний `320p` GPU-даунскейлер**: `ffmpeg` (`CUVID` + `h264_nvenc` з низьким пріоритетом, без CPU-спайків), кеш 150 МБ і миттєвий passthrough для малих (`<= 340 px`) та великих (`> 150 МБ`) відео.
- **Оптимізація фону**: адаптивний backoff на статичних кадрах, полегшений Chrome, пауза UI/прев'ю/телеметрії та очищення RAM у треї.

</details>
