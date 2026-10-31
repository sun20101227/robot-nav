#!/usr/bin/env bash
# Voice assistant on the robot's board (Debian 12, next to the robot stack from install_debian.sh):
# Open-LLM-VTuber + the robot-nav patch, offline speech (SenseVoice ASR, MeloTTS), Ollama with a small local model,
# the robot-navigation MCP tools, a systemd service and a kiosk browser that owns the microphone.
#
#   sudo bash voice/install_voice.sh --user robot [--no-ollama] [--model qwen2.5:1.5b] [--pc-ollama URL] [--tts edge]
#   --root DIR   stage only the files this script writes under DIR (no network, no systemctl), for checking on a PC
#
# Never reads or writes a key: put DEEPSEEK_API_KEY into /etc/yachiyo/voice.env yourself (sudoedit). Without it the
# assistant answers from the local model only.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
USER_NAME=robot; ROOT=""; OLLAMA=1; MODEL="qwen2.5:1.5b"; PC_OLLAMA=""; TTS=sherpa
UPSTREAM=https://github.com/Open-LLM-VTuber/Open-LLM-VTuber.git
UPSTREAM_COMMIT=992309c
TTS_URL=https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-melo-tts-zh_en.tar.bz2
while [ $# -gt 0 ]; do
  case "$1" in
    --user) USER_NAME="$2"; shift 2 ;;
    --no-ollama) OLLAMA=0; shift ;;
    --model) MODEL="$2"; shift 2 ;;
    --pc-ollama) PC_OLLAMA="$2"; shift 2 ;;
    --tts) TTS="$2"; shift 2 ;;
    --root) ROOT="$(realpath -m "$2")"; shift 2 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
step() { echo "== $*"; }
as_user() { sudo -u "$USER_NAME" -H bash -c "$*"; }
HOME_DIR="$(getent passwd "$USER_NAME" | cut -d: -f6 || true)"; HOME_DIR="${HOME_DIR:-/home/$USER_NAME}"
VT="$HOME_DIR/Open-LLM-VTuber"
TOKEN="$HOME_DIR/.config/yachiyo/assistant.token"

stage_files() {
  step "service, settings and kiosk autostart"
  install -d "$ROOT/etc/systemd/system" "$ROOT/etc/yachiyo" "$ROOT$HOME_DIR/.config/autostart"
  sed -e "s#^User=robot\$#User=$USER_NAME#" -e "s#/home/robot/#$HOME_DIR/#g" "$HERE/yachiyo-voice.service" \
    > "$ROOT/etc/systemd/system/yachiyo-voice.service"
  if [ ! -e "$ROOT/etc/yachiyo/voice.env" ]; then
    install -m 0600 "$HERE/voice.env" "$ROOT/etc/yachiyo/voice.env"   # the key goes here; root-only file
  else
    echo "kept the existing /etc/yachiyo/voice.env"
  fi
  install -m 0644 "$HERE/yachiyo-voice-kiosk.desktop" "$ROOT$HOME_DIR/.config/autostart/yachiyo-voice-kiosk.desktop"
}

if [ -n "$ROOT" ]; then stage_files; echo "staged under $ROOT"; exit 0; fi

[ "$(id -u)" = 0 ] || { echo "run as root (sudo)" >&2; exit 1; }
id "$USER_NAME" >/dev/null 2>&1 || { echo "user $USER_NAME does not exist" >&2; exit 1; }

step "system packages (audio, kiosk browser, uv)"
apt-get update -qq
apt-get install -y -qq git curl bzip2 ffmpeg portaudio19-dev libasound2-dev pipx chromium >/dev/null
as_user "pipx install uv >/dev/null 2>&1 || pipx upgrade uv >/dev/null; pipx ensurepath >/dev/null"
UV="$HOME_DIR/.local/bin/uv"

step "Open-LLM-VTuber $UPSTREAM_COMMIT + robot-nav patch in $VT"
if [ ! -d "$VT/.git" ]; then
  as_user "git clone -q '$UPSTREAM' '$VT'"
fi
as_user "cd '$VT' && git fetch -q origin && git checkout -q -B robot-nav $UPSTREAM_COMMIT && \
  git -c user.name=robot-nav -c user.email=robot-nav@localhost am -q '$HERE/vtuber-robot-nav.patch'"

step "Python environment (uv sync; CPU only, a few minutes)"
as_user "cd '$VT' && '$UV' sync -q"

if [ "$TTS" = sherpa ]; then
  step "offline Chinese TTS model (MeloTTS zh_en, about 170 MB)"
  as_user "mkdir -p '$VT/models' && cd '$VT/models' && [ -d vits-melo-tts-zh_en ] || \
    (curl -fL --retry 3 -o tts.tar.bz2 '$TTS_URL' && tar xjf tts.tar.bz2 && rm tts.tar.bz2)"
fi

if [ "$OLLAMA" = 1 ]; then
  step "Ollama + $MODEL (local fallback when the cloud is unreachable)"
  command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
  systemctl enable --now ollama >/dev/null
  ollama pull "$MODEL"
fi

step "assistant token from the robot container (copied, never printed)"
install -d -m 0700 -o "$USER_NAME" -g "$USER_NAME" "$(dirname "$TOKEN")"
docker exec yachiyo-robot cat /root/.local/share/yachiyo_operator/assistant.token > "$TOKEN.tmp"
install -m 0600 -o "$USER_NAME" -g "$USER_NAME" "$TOKEN.tmp" "$TOKEN"; rm -f "$TOKEN.tmp"

step "VTuber configuration (conf.robot-nav.yaml, mcp_servers.json)"
EXTRA=(); [ -n "$PC_OLLAMA" ] && EXTRA+=(--pc-ollama "$PC_OLLAMA")
as_user "cd '$VT' && .venv/bin/python '$HERE/make_vtuber_conf.py' --vtuber '$VT' --token-file '$TOKEN' \
  --python '$VT/.venv/bin/python' --allow-hardware --board-model '$MODEL' --tts '$TTS' ${EXTRA[*]:-}"
[ -e "$VT/conf.yaml" ] || as_user "cp '$VT/conf.robot-nav.yaml' '$VT/conf.yaml'"

stage_files
systemctl daemon-reload
systemctl enable --now yachiyo-voice.service
echo
echo "Done. The assistant answers at http://127.0.0.1:12393 (kiosk browser after the next desktop login)."
echo "Cloud model: sudoedit /etc/yachiyo/voice.env (DEEPSEEK_API_KEY=...), then: sudo systemctl restart yachiyo-voice"
echo "Logs: journalctl -u yachiyo-voice -f   (which tier answered is logged as 'answering with tier')"
