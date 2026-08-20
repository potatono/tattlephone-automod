#!/bin/bash
# Installs the tools and models needed by tattle-automod.
# Requires Homebrew. Safe to re-run; skips anything already installed.
set -euo pipefail

WHISPER_MODEL="mlx-community/whisper-large-v3-turbo"
ANALYSIS_MODEL="qwen2.5:14b-instruct-q4_K_M"

if ! command -v brew >/dev/null; then
    echo "error: Homebrew is required (https://brew.sh)" >&2
    exit 1
fi

# --- brew packages -----------------------------------------------------------
for pkg in ollama pipx ffmpeg; do
    if brew list "$pkg" >/dev/null 2>&1; then
        echo "ok: $pkg already installed"
    else
        echo "installing $pkg..."
        brew install "$pkg"
    fi
done

# --- mlx-whisper (speech-to-text) --------------------------------------------
if command -v mlx_whisper >/dev/null; then
    echo "ok: mlx-whisper already installed"
else
    echo "installing mlx-whisper..."
    pipx ensurepath
    pipx install mlx-whisper
fi

# --- ollama server -----------------------------------------------------------
started_ollama=0
if ! pgrep -x ollama >/dev/null; then
    echo "starting ollama..."
    ollama serve >/dev/null 2>&1 &
    started_ollama=1
    sleep 3
fi

# --- analysis model ----------------------------------------------------------
if ollama list | grep -q "$ANALYSIS_MODEL"; then
    echo "ok: $ANALYSIS_MODEL already pulled"
else
    echo "pulling $ANALYSIS_MODEL (~9 GB)..."
    ollama pull "$ANALYSIS_MODEL"
fi

if [ "$started_ollama" = 1 ]; then
    pkill -x ollama || true
fi

# --- whisper model -----------------------------------------------------------
# Transcribing a short clip forces mlx-whisper to download and cache the model.
if [ -d "$HOME/.cache/huggingface/hub/models--${WHISPER_MODEL//\//--}" ]; then
    echo "ok: $WHISPER_MODEL already cached"
else
    echo "downloading $WHISPER_MODEL (~1.5 GB)..."
    tmp=$(mktemp -d)
    say -o "$tmp/test.aiff" "testing one two three"
    mlx_whisper --model "$WHISPER_MODEL" --output-dir "$tmp" "$tmp/test.aiff" >/dev/null
    rm -rf "$tmp"
fi

echo "done: all models installed"
