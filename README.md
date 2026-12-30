# Kraken Stats

Професійна десктопна студія та рендерер круглого дисплея **NZXT Kraken Z (320×320)** у стилі **Material 3 Expressive**.

## Можливості

- **Material 3 Expressive інтерфейс** (Tkinter + 2× суперсемплінг PIL/Canvas, варіативний `Roboto.ttf`, DPI-масштабування, Win11 заокруглені кути, системний трей і автозапуск Windows).
- **5 кольорових тем із живим перемиканням**: *Ірис*, *М'ята*, *Корал*, *Бурштин*, *Кобальт*.
- **Дизайн круглого LCD (320×320)** у стилі Wear OS / M3 Expressive (`Expressive` та `Мінімал`):
  - **1 метрика**: повнорозмірний циферблат 270°.
  - **2 метрики**: дві півсфери з вигнутими дугами 132°.
  - **3 метрики**: трисекторні радіальні капсули (2 круги + stadium pill) і дуги 104°.
  - **4+ метрик**: 4-квадрантні круглі ускладнення (`4 × 74°`) і центральний хаб (`+N` при >4).
  - **Карусель**: слайди по черзі з M3-індикаторами.
  - **Годинник**: циферблат із секундною дугою.
- **Швидкісний веб-режим** (Playwright + CDP JPEG):
  - `FastKrakenLCD` із double-buffering (bucket 0/1 ping-pong) та single-chunk WinUSB bulk передачею (~**13 FPS** на `Kraken Z 0x1E71:0x3008`).
  - Підтримка живих JS/Socket.IO сторінок без примусового перезавантаження.
  - **Локальний даунскейлер `320p`** (`ffmpeg` + NVENC `h264_nvenc` / `libwebp_anim` / Pillow): автоматично стискає фото, GIF (в анімований WebP) та відео (через локальний HTTP Range-проксі).
  - Вибір частоти кадрів: **`Макс` | `15` | `5` | `1` FPS**.

## Структура проєкту

- `kraken_z_stats_app.py` — головний застосунок (студія, трей, автозапуск, фокус вікна).
- `engine.py` — телеметрія (`psutil`, потокобезпечний `NVMLHelper`, `liquidctl`), `FastKrakenLCD`, `WebCaptureWorker` та `StatsEngine`.
- `lcd_renderer.py` — 2× суперсемплені рендерери круглого 320×320 LCD та іконки.
- `m3_theme.py` — кольорові ролі Material 3 Expressive, 5 тем та завантажувач `Roboto.ttf`.
- `m3_widgets.py` — набір власних high-DPI M3 Expressive віджетів для Tkinter.
- `media_downscaler.py` — локальний даунскейлер зображень/GIF та HTTP Range-проксі для відео.
- `build_exe.ps1` — скрипт збірки `KrakenStats.exe` через PyInstaller.

## Запуск із вихідного коду

```powershell
pip install -r requirements.txt
python kraken_z_stats_app.py
```

## Збірка EXE

```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

Готовий виконуваний файл з'явиться в `_dist_build\KrakenStats\KrakenStats.exe`.
