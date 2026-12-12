<p align="center"><img src="assets/YTD.png" alt="Social Studio" width="96"></p>

<h1 align="center">Social Studio for macOS</h1>
<p align="center">Download social videos. Trim with frame-level control. Prepare them for vertical publishing.<br>A local desktop application, without intermediary download sites.</p>
<p align="center"><strong>Version 3.4.1</strong> · macOS · Python / PySide6 · FFmpeg</p>
<p align="center"><a href="https://github.com/AlbertoGigantelliGabriele/Social-Downloader/archive/refs/heads/main.zip"><strong>Download source ZIP</strong></a> · <a href="#installation">Installation</a> · <a href="PRIVACY.md">Privacy</a></p>

## Editing

![Illustrative preview of Social Studio 3.4.1 editing workspace: vertical viewer, personal Follow overlay, frame timeline and export](docs/interface-preview.svg)

*Illustration of the current Italian interface, not a macOS screenshot. Demo video and profile are fictional.*

- **Precise trim:** drag the yellow timeline handles or mark in/out at a source frame. Zoom the timeline to inspect a small interval; the thumbnails are refreshed for the visible range. Source timestamps also support variable-frame-rate video.
- **Vertical framing:** zoom, pan, blur and darken the background, using the inspector or dragging and scrolling on the preview.
- **Playback with audio:** play/pause and speaker controls appear over the viewer. Listening is independent of the export audio checkbox. A lightweight Qt preview is used during playback; FFmpeg reconstructs the precise paused frame.
- **My Follow animation (Il mio Seguimi):** configure your own profile photo or text, position the animation, and choose manual timing, the start or the end of the selected clip. Short clips can retime the animation to preserve its checkmark. The advanced sliders and external transparent overlays are available under Opzioni.
- **Drafts and defaults:** per-source editing state saves automatically. Restore or delete drafts without removing source media or exports. Save framing, overlay and audio settings as defaults for new videos; existing drafts keep their settings.
- **Export:** one continuous selected interval, 1080 × 1920 MP4, H.264 at 30 or 60 FPS, optional AAC audio. FFmpeg combines trimming, framing and overlays in one encode, then FFprobe verifies the output before saving it without overwriting existing files.

## Download

![Illustrative preview of the 3.4.1 downloader with side-by-side video preview and format controls](docs/download-preview.svg)

*Illustration with the sidebar expanded. The downloader stacks its panels on narrow windows.*

- Single-video links from YouTube, Instagram and TikTok, subject to platform availability.
- Original quality (MKV), H.264/AAC MP4 for iMovie compatibility, or M4A audio. Available qualities and estimated file sizes depend on source metadata.
- Automatic analysis after pasting a link; queue, completion history, retries, partial-download recovery and notifications.
- Optional Safari authentication for Instagram or TikTok, only with explicit consent. See [Privacy](PRIVACY.md) before granting browser access.
- Open a completed download directly in Editing. Both workspaces share a destination folder.

## Screen recording (experimental)

Click **Registra schermo** in the top toolbar. Choose a monitor, select a rectangle, choose 30 or 60 FPS and optionally capture system audio, then start. Click **Ferma e salva** to finalize a local H.264 MP4 in the shared destination. The recording appears in history and can open directly in Editing.

Requires macOS 15 or newer, Xcode Command Line Tools with a macOS 15+ SDK (`xcode-select --install`), FFprobe and screen recording permission. The native helper is compiled locally when first needed in a recorder session. The region is confined to one monitor; frame rate is a target, not a guarantee. System audio can include sounds from other apps; microphone audio is not recorded. Protected content may appear black. No recording is uploaded. Only capture content you are authorized to record. The native capture path needs testing on a Mac.

## What's new in 3.4.1

The editor returns to a **single selected interval** rather than a list of multiple cuts. The built-in standard Follow profile is removed: configure your own profile, or import an external overlay. Existing drafts and defaults referencing the retired standard overlay open with no overlay and preserve the other settings. When an older multi-cut draft is first rewritten, the prior version is kept as a `.v33` recovery file until that draft is deleted.

The animation base in `assets/seguimi.zip` is required by the app. It contains the generic transparent animation, not a packaged personal portrait. Your photo, text and generated animation cache stay local.

## Controls

The Streamlit-inspired sidebar expands and collapses with the double chevrons. The gear opens settings; no permanent large navigation controls take up the workspace.

| Shortcut | Action |
| --- | --- |
| Cmd + 1 / Cmd + 2 | Switch Download / Editing |
| Esc | Collapse the open sidebar |
| Left / Right | Move one source frame |
| Shift + Left / Right | Move ten frames |
| I / O | Mark the first / last included source frame |
| Space | Play / pause |
| Cmd + Z / Cmd + Shift + Z | Undo / redo trim changes |
| Mouse wheel over timeline | Zoom around the playhead |

Timeline shortcuts apply when it has focus. Export uses constant output FPS, so the number of output frames can differ from the selected source frame count. Social Studio is not a multitrack editor.

## Installation

> **Required animation asset:** before installing or running the full test suite, verify that `assets/seguimi.zip` exists. If it is temporarily missing from this repository, copy the original generic template into `assets/` (do not extract it). The personal Follow animation and its tests require this archive. Do not install an incomplete source snapshot.

**Source distribution.** No signed/notarized app or installable DMG is provided here. Build locally on macOS with [Homebrew](https://brew.sh/).

1. Download the [source ZIP](https://github.com/AlbertoGigantelliGabriele/Social-Downloader/archive/refs/heads/main.zip), or clone the repository.
2. Extract the archive and close any running copy of Social Studio, Social Downloader or YTD.
3. Review the installer, then run in Terminal from the extracted project directory:

```bash
bash Installa_YTD.command
```

The installer uses an isolated temporary build, installs missing dependencies, runs the test suite, and installs `Social Studio.app` in Applications (or your user Applications folder). Recognized earlier versions are backed up. Existing downloads, preferences, drafts and the shared folder are retained. The app is not Apple-notarized; never disable Gatekeeper globally.

### Run from source

```bash
brew install ffmpeg deno
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest -v
python main.py
```

Python 3.12 is also supported by the installer. To build a local application bundle, run `bash build_mac.sh` after preparing `.venv`.

## Project structure

| Path | Purpose |
| --- | --- |
| `main.py`, `engine.py`, `preview.py` | Navigation, downloader and metadata |
| `editor_ui.py`, `editor_work.py` | Editor UI, drafts and defaults |
| `canvas.py`, `playback.py` | Interactive viewer and Qt audio/video playback |
| `timeline_model.py`, `timeline_ui.py` | Source timestamps and timeline controls |
| `video_edit.py`, `overlay.py` | FFmpeg composition and personal Follow generation |
| `studio_project.py` | Local project state, recovery and migration |
| `assets/` | App icons and generic Follow animation base |
| `test_*.py` | Unit and FFmpeg integration tests |

## Verification and limitations

58 automated tests passed on Linux with the complete source package (including `assets/seguimi.zip`), including actual FFmpeg exports, VFR trimming, alpha overlay timing, creator personalization, draft migration and recovery. The macOS application build, native Qt interface and audio-device behavior were not retested in this environment. Actual platform access and available formats can change. Preview playback is lightweight and may not exactly match the final encoded frame; the paused preview and export use FFmpeg.

Downloads and editing run locally; the downloader contacts the selected platform and its media hosts. No automatic update check is included. Only download media you are authorized to save and respect applicable law and platform terms.

See [Privacy](PRIVACY.md) for storage paths and Safari permissions. Social Studio is the evolution of Social Downloader; the original repository name and history are retained.
