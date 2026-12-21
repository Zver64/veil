#!/usr/bin/env bash
# Build the Windows app into packaging/dist/Veil/Veil.exe (window + tray; with arguments it runs
# the veil CLI). PyInstaller builds for the system it runs on: run it on Windows for Veil.exe.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p packaging/build
uv run python -c "from veil.app.icon import image; image('on', 256).save('packaging/build/veil.ico', sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)])"
uv run --with pyinstaller pyinstaller --noconfirm --clean --windowed --name Veil --icon packaging/build/veil.ico \
  --distpath packaging/dist --workpath packaging/build --specpath packaging/build \
  --collect-submodules veil --collect-data veil \
  --collect-data natasha --collect-data navec --collect-data slovnet --collect-data razdel \
  --collect-data yargy --collect-data ipymarkup \
  --collect-data pymorphy3 --collect-data pymorphy3_dicts_ru --collect-data pymorphy2_dicts_ru \
  --copy-metadata pymorphy3_dicts_ru --copy-metadata pymorphy2_dicts_ru --copy-metadata veil-proxy \
  --collect-submodules pystray --hidden-import PIL._tkinter_finder \
  packaging/veil_main.py
