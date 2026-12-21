#!/usr/bin/env bash
# Build veil into a folder with one executable: packaging/dist/veil/veil(.exe).
# PyInstaller builds for the system it runs on: run it on Windows for veil.exe.
set -euo pipefail
cd "$(dirname "$0")/.."
uv run --with pyinstaller pyinstaller --noconfirm --clean --name veil \
  --distpath packaging/dist --workpath packaging/build --specpath packaging/build \
  --collect-submodules veil --collect-data veil \
  --collect-data natasha --collect-data navec --collect-data slovnet --collect-data razdel \
  --collect-data yargy --collect-data ipymarkup \
  --collect-data pymorphy3 --collect-data pymorphy3_dicts_ru --collect-data pymorphy2_dicts_ru \
  --copy-metadata pymorphy3_dicts_ru --copy-metadata pymorphy2_dicts_ru --copy-metadata veil-proxy \
  packaging/veil_main.py
