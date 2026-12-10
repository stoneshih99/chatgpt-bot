#!/bin/sh
set -eu
cd "$(dirname "$0")"

finish() {
    if [ "$?" -ne 0 ] && [ -t 0 ]; then
        printf '\n請查看上方訊息，按 Enter 結束。'
        read -r _ || :
    fi
}
trap finish EXIT
printf '\n  Doremi  ·  正在準備圖形安裝程式，請保留這個視窗。\n'
. ./deploy/uv.sh
ensure_uv
uv run --no-project --python 3.13 --with PySide6-Essentials==6.10.2 python -m tools.gui
