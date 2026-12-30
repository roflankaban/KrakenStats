$ErrorActionPreference = "Stop"

Write-Host "Generating kraken_stats.ico..." -ForegroundColor Cyan
python -c "from lcd_renderer import _icon_master; _icon_master().save('kraken_stats.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed" }

Write-Host "Running PyInstaller build..." -ForegroundColor Cyan
pyinstaller --noconfirm --clean --onedir --windowed `
    --name KrakenStats `
    --icon kraken_stats.ico `
    --add-data "fonts/Roboto.ttf;fonts" `
    --hidden-import winusbcdc `
    --hidden-import pystray._win32 `
    --collect-all libusb_package `
    --distpath _dist_build --workpath _build_tmp `
    kraken_z_stats_app.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

Write-Host "Build completed: _dist_build\KrakenStats\KrakenStats.exe" -ForegroundColor Green
