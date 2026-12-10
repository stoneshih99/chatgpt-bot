# Invoked over OpenSSH. Standard input contains only the allowlisted release tarball.
set -eu
umask 077
fail() { echo "$1" >&2; exit 1; }
[ "$(id -u)" -ne 0 ] || fail '請用一般帳號部署，請勿使用 root。'
for program in tar curl systemctl loginctl; do
    command -v "$program" >/dev/null || fail "VM 缺少 $program，請先查看 docs/INSTALL_VM.md。"
done
systemctl --user show -p Version --value >/dev/null || fail '無法連接 systemd 使用者服務，請使用支援此功能的 VM。'
app="$HOME/chatgpt-bot"
unit="$HOME/.config/systemd/user/doremi.service"
if [ -e "$app" ] || [ -L "$app" ]; then
    if [ -L "$app" ] || [ ! -f "$app/.doremi-install-v1" ]; then
        fail 'VM 已有 ~/chatgpt-bot，為保護資料不會覆寫。請查看 VM 指南。'
    fi
fi
if [ -e "$unit" ] || [ -L "$unit" ]; then
    if [ -L "$unit" ] || ! cmp -s "$unit" "$app/deploy/doremi.service"; then
        fail 'VM 已有不同的同名服務，安裝已停止。'
    fi
fi
linger=$(loginctl show-user "$(id -un)" -p Linger --value)
case "$linger" in
    yes) ;;
    no) exit 42 ;;
    *) fail '無法確認 Linger 狀態。' ;;
esac
if [ ! -d "$app" ]; then
    stage=$(mktemp -d "$HOME/.doremi-stage.XXXXXXXX")
    trap 'rm -rf -- "$stage"' EXIT
    tar -xzf - -C "$stage"
    touch "$stage/.doremi-install-v1"
    mv -T -n -- "$stage" "$app"
    [ ! -d "$stage" ] || fail '安裝目錄已存在，沒有覆寫。'
    trap - EXIT
else
    cat >/dev/null
    echo '找到既有安裝，保留 VM 上的版本及資料。'
fi
cd "$app"
if [ ! -f "$unit" ] || ! systemctl --user is-active --quiet doremi.service; then
    # shellcheck source=deploy/uv.sh
    . ./deploy/uv.sh
    ensure_uv
    echo '正在安裝 VM 工作台與相依套件。'
    uv sync --quiet --locked --no-dev --python 3.13
    .venv/bin/python -c 'import socket; s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("127.0.0.1", 8751)); s.close()' || fail 'VM 的 8751 已被占用，請先確認原服務。'
    mkdir -p "$HOME/.config/systemd/user"
    if [ ! -f "$unit" ]; then
        install -m 0644 deploy/doremi.service "$unit"
    fi
    systemctl --user daemon-reload
    systemctl --user enable --now doremi.service
fi
systemctl --user is-enabled --quiet doremi.service || fail '服務未設為開機啟動，請檢查 systemd。'
i=0
while [ "$i" -lt 30 ]; do
    if systemctl --user is-active --quiet doremi.service && curl --noproxy '*' -fs --max-time 2 http://127.0.0.1:8751/ | grep -q 'Doremi ｜ Bot 工作台'; then
        echo 'VM 工作台已就緒。'
        exit 0
    fi
    i=$((i + 1))
    sleep 1
done
fail 'VM 未就緒，請在 VM 執行 journalctl --user -u doremi.service -n 50 --no-pager。'
