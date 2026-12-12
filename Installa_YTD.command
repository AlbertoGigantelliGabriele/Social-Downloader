#!/bin/bash
set -euo pipefail
SOURCE="$(cd "$(dirname "$0")" && pwd)"
if [[ "$(uname -s)" != Darwin ]]; then echo 'Questo installer richiede macOS.'; exit 1; fi
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v brew >/dev/null; then
  echo 'Installa prima Homebrew dal sito ufficiale https://brew.sh/.'; exit 1
fi
echo 'Social Studio 3.4.1 — installazione locale'
echo 'Chiudi Social Studio, Social Downloader o YTD prima di proseguire.'
read -r -p 'Premi Invio quando l’app è chiusa. '
# The bundle is built outside Downloads. Nothing in Downloads is deleted.
WORK="$(mktemp -d "${TMPDIR:-/tmp}/socialdownloader-build.XXXXXX")"
STAGE=''
cleanup() {
  if [[ -n "$STAGE" ]]; then
    if [[ -e "$STAGE/previous.app" ]]; then
      echo "Copia precedente conservata in $STAGE/previous.app"
    else
      /bin/rm -rf -- "$STAGE"
    fi
  fi
  /bin/rm -rf -- "$WORK"
}
trap cleanup EXIT
trap 'echo "Installazione interrotta. Leggi il messaggio precedente."' ERR
for f in main.py screen_recording.py engine.py preview.py video_edit.py editor_ui.py studio_project.py editor_work.py canvas.py playback.py timeline_model.py timeline_ui.py overlay.py requirements.txt build_mac.sh test_engine.py test_preview.py test_social.py test_video_edit.py test_studio32.py test_seguimi.py test_studio33.py test_studio34.py test_studio341.py; do cp "$SOURCE/$f" "$WORK/"; done
/usr/bin/ditto "$SOURCE/assets" "$WORK/assets"
cd "$WORK"
if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null || ! command -v deno >/dev/null; then
  brew install ffmpeg deno
fi
if ! command -v python3.13 >/dev/null && ! command -v python3.12 >/dev/null; then brew install python@3.13; fi
if command -v python3.13 >/dev/null; then PY=python3.13; else PY=python3.12; fi
"$PY" -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest -v
YTD_NO_OPEN=1 bash build_mac.sh
APP='Social Studio.app'
[[ -d "dist/$APP" ]]
# Standard system Applications folder; no sudo or Gatekeeper changes.
ROOT='/Applications'
if [[ ! -w "$ROOT" ]]; then
  ROOT="$HOME/Applications"; mkdir -p "$ROOT"
  echo 'Applicazioni di sistema non scrivibile: uso Applicazioni del tuo utente.'
fi
DEST="$ROOT/$APP"
BACKUPS="$HOME/Library/Application Support/LocalYTD/Backups"
mkdir -p "$BACKUPS"
STAMP="$(date +%Y%m%d-%H%M%S)-$$"
owned_app() {
  [[ -d "$1" && ! -L "$1" ]] && [[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$1/Contents/Info.plist" 2>/dev/null || true)" == 'local.ytd.app' ]]
}
if [[ -e "$DEST" || -L "$DEST" ]] && ! owned_app "$DEST"; then
  echo "Esiste già un’app diversa in $DEST. Nessun file sovrascritto."; exit 1
fi
STAGE="$(mktemp -d "$ROOT/.socialdownloader-install.XXXXXX")"
/usr/bin/ditto "dist/$APP" "$STAGE/$APP"
OLD=''
if [[ -e "$DEST" ]]; then
  OLD="$STAGE/previous.app"
  mv "$DEST" "$OLD"
fi
if ! mv "$STAGE/$APP" "$DEST"; then
  if [[ -n "$OLD" && -d "$OLD" && ! -e "$DEST" ]]; then
    if ! mv "$OLD" "$DEST"; then
      echo "Ripristino manuale necessario: $OLD"; STAGE=''
    fi
  fi
  echo 'Impossibile installare la nuova versione.'; exit 1
fi
if [[ -n "$OLD" ]]; then
  if ! mv "$OLD" "$BACKUPS/Social Studio-$STAMP.app"; then
    echo "Backup conservato in $OLD"; STAGE=''
  fi
fi
# Retire only known older bundles after successful installation; keep backups outside Applications.
for legacy in "$HOME/Applications/YTD.app" '/Applications/YTD.app' "$HOME/Applications/Social Downloader.app" '/Applications/Social Downloader.app' "$HOME/Applications/$APP" "/Applications/$APP"; do
  [[ "$legacy" != "$DEST" ]] || continue
  if owned_app "$legacy"; then
    backup="$BACKUPS/$(basename "$(dirname "$legacy")")-$(basename "$legacy" .app)-$STAMP-$( [[ "$legacy" == /Applications/* ]] && echo system || echo user ).app"
    if mv "$legacy" "$backup"; then echo "Versione precedente archiviata: $backup"; else echo "Copia precedente lasciata in $legacy"; fi
  fi
done
echo "Installato: $DEST"
/usr/bin/open "$DEST"
echo 'Puoi eliminare la cartella estratta in Download dopo aver verificato l’app.'
