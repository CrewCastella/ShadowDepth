#!/bin/bash
# ShadowDepth installer for macOS (Apple Silicon). Double click this file in Finder.
#
# The first time, macOS may say it cannot be opened: right click the file, choose "Open",
# then "Open" again. Options are passed to installer/setup.py:
#   ./install.command --backend cpu     use the CPU only (very slow)
#   ./install.command --skip-model --no-shortcut --force --dry-run

cd "$(dirname "$0")" || exit 1

install_shadowdepth() {
    if [ "$(uname -m)" != "arm64" ]; then
        echo "ShadowDepth needs a Mac with Apple Silicon (M1 or later)."
        return 1
    fi

    local uv
    uv="$(command -v uv)"
    [ -z "$uv" ] && [ -x "$HOME/.local/bin/uv" ] && uv="$HOME/.local/bin/uv"
    if [ -z "$uv" ]; then
        echo "==> Installing uv (https://docs.astral.sh/uv/)"
        curl -LsSf https://astral.sh/uv/install.sh | sh || return 1
        uv="$HOME/.local/bin/uv"
        [ -x "$uv" ] || { echo "Could not install uv. See https://docs.astral.sh/uv/getting-started/installation/"; return 1; }
    fi

    echo "==> Preparing Python 3.12"
    "$uv" python install 3.12 || { echo "uv could not install Python 3.12."; return 1; }
    # The base interpreter managed by uv, never a venv: setup.py may recreate .venv.
    local python
    python="$("$uv" python find --managed-python --system 3.12)"
    [ -n "$python" ] || { echo "Python 3.12 was not found after installation."; return 1; }

    SHADOWDEPTH_UV="$uv" "$python" -I installer/setup.py "$@"
}

install_shadowdepth "$@"
result=$?
if [ $result -ne 0 ]; then
    echo
    echo "Installation failed. Details: $(pwd)/cache/setup.log"
fi
echo
# Keep the window open when started by double click.
if [ -t 0 ]; then read -r -p "Press Enter to close this window"; fi
exit $result
