# Source this file from the installation directory. No shell profile changes.
ensure_uv() {
    if [ -x "$PWD/.doremi-tools/uv" ]; then
        PATH="$PWD/.doremi-tools:$PATH"
    elif ! command -v uv >/dev/null 2>&1; then
        if [ -x "$HOME/.local/bin/uv" ]; then
            PATH="$HOME/.local/bin:$PATH"
        else
            echo '正在準備 uv 0.13.13，首次使用需要網路連線。'
            (
                set -eu
                umask 077
                script=$(mktemp)
                trap 'rm -f "$script"' EXIT
                curl --fail --silent --show-error --location --proto '=https' --max-time 90 \
                    https://astral.sh/uv/0.13.13/install.sh -o "$script"
                if command -v sha256sum >/dev/null 2>&1; then
                    actual=$(sha256sum "$script")
                else
                    actual=$(shasum -a 256 "$script")
                fi
                if [ "${actual%% *}" != "6a1d7a83617dc91eaf8a991bc49a9995582d729805fb49eccc4706e9066c0f4d" ]; then
                    echo 'uv 安裝程式校驗失敗，已停止。請依指南手動安裝 uv。' >&2
                    exit 1
                fi
                UV_UNMANAGED_INSTALL="$PWD/.doremi-tools" sh "$script" </dev/null
            )
            PATH="$PWD/.doremi-tools:$PATH"
        fi
    fi
    export PATH
    uv --version
}
