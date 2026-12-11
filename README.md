<p align="center">
  <img src="assets/YTD.png" width="100" alt="Social Studio icon">
</p>

<h1 align="center">Social Studio for macOS</h1>

<p align="center">
  Download, trim and prepare vertical videos for social media — in one local desktop application.
</p>

<p align="center">
  <strong>Version 3.2.3</strong> · Python &amp; PySide6 · FFmpeg · macOS
</p>

<p align="center">
  <a href="https://github.com/AlbertoGigantelliGabriele/Social-Downloader/archive/refs/heads/main.zip"><strong>Download source ZIP</strong></a> ·
  <a href="#installation">Installation</a> ·
  <a href="PRIVACY.md">Privacy</a>
</p>

## Editing

![Illustrative Social Studio editor with a collapsible sidebar, overlay controls and frame-based timeline](docs/interface-preview.svg)

*Illustrative preview of the 3.2.3 interface, with the sidebar expanded. The example media and values are fictional; the application UI is currently in Italian.*

Prepare a social-ready clip without opening a separate editor:

- Import local video files or open a completed download from the history.
- Select an exact interval using frame-snapped trim handles, real video thumbnails and a zoomable timeline.
- Step through individual source frames, including variable-frame-rate footage.
- Adjust zoom and position in a vertical 9:16 canvas; advanced controls adjust background blur and darkening.
- Generate an animated **Seguimi** (Follow me) overlay from a reusable local creator profile, with an editable avatar, username and call to action.
- Import external video or image overlays, including compatible MOV and PNG files with alpha transparency. Position and time them with sliders or the mouse.
- Export 1080 × 1920 MP4 (H.264, 30 or 60 FPS) with optional AAC audio. Framing, trimming and overlay composition happen in one encoding pass.

The original file is never overwritten. The output is checked with FFprobe before publication to the destination folder.

## Download

![Illustrative Social Studio downloader workspace showing format selection and a completed download](docs/download-preview.svg)

- Supported single-video links: YouTube, Instagram and TikTok, subject to availability and platform restrictions.
- Original-quality MKV, iMovie-compatible MP4 (H.264/AAC), or M4A audio.
- Automatic metadata analysis, thumbnails, available quality selection and file-size estimates when supplied by the platform.
- Sequential download queue, local history, completion notifications, retry and partial-download recovery when supported.
- Optional Safari authentication for Instagram and TikTok, only with explicit consent.
- Downloaded media is checked before being saved; warnings are logged separately from fatal errors.

Download and Editing share the destination folder. Downloads can continue while you work in the editor.

## Navigation

The 3.2.3 sidebar is inspired by Streamlit: expand or collapse it using the double-chevron buttons. It is integrated into the layout, not a floating overlay; it gives the workspace its width back when closed. Its state is saved locally. Settings are available through the gear icon.

| Shortcut | Action |
| --- | --- |
| Cmd + 1 / Cmd + 2 | Switch between Download and Editing |
| Esc | Collapse the sidebar when open |
| Left / Right | Move one source frame (timeline focused) |
| Shift + Left / Right | Move ten frames |
| I / O | Mark the beginning / last included frame |
| Space | Play or pause the preview |
| Cmd + Z / Cmd + Shift + Z | Undo or redo trim changes |

The editor currently supports one continuous selected interval per source, not a multitrack editing project. Playback preview is silent and uses 15 FPS; frame stepping uses source timestamps. Exports use a constant 30 or 60 FPS.

## Installation

**Source distribution.** A signed/notarized application or installable DMG is not provided here. Build and install locally on macOS with [Homebrew](https://brew.sh/).

1. Download the [source ZIP](https://github.com/AlbertoGigantelliGabriele/Social-Downloader/archive/refs/heads/main.zip) or clone the repository.
2. Extract the archive and close any running copy of Social Studio, Social Downloader or YTD.
3. Review the installer, then open Terminal in the extracted project directory and run:

```bash
bash Installa_YTD.command
```

The installer installs the required dependencies if missing, builds in an isolated temporary environment, runs the test suite, and installs Social Studio.app under Applications (or your user's Applications folder if necessary). Recognized previous versions are backed up. Existing preferences, history, downloaded videos and the shared folder are preserved.

### Run from source

Requirements: macOS, Homebrew, Python 3.12 or 3.13, FFmpeg and Deno.

```bash
brew install ffmpeg deno
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest -v
python main.py
```

Use python3.12 instead if that is your installed Python version. For a local app bundle, run `bash build_mac.sh` after installing the dependencies in .venv.

Never disable Gatekeeper globally. The local build is not Apple-notarized.

## Project structure

| File | Purpose |
| --- | --- |
| main.py | Application, sidebar, download workflow |
| engine.py / preview.py | Download engine and media metadata |
| editor_ui.py | Editing workspace, creator controls and export |
| timeline_ui.py / timeline_model.py | Interactive timeline and source-frame index |
| video_edit.py | Shared FFmpeg preview/export composition |
| overlay.py | Local creator badge and overlay model |
| assets/ | Original PNG and macOS ICNS app icon |
| test_*.py | Unit and FFmpeg integration tests |
| Installa_YTD.command / build_mac.sh | macOS installation and build |

## Quality, privacy and limitations

- 40 non-GUI unit and integration tests passed on Linux, including actual FFmpeg exports, VFR frame selection, single-frame trim, alpha overlays, audio and output validation.
- Python and shell syntax checked. The PySide6 interface, sidebar animation, macOS build and real-world platform compatibility still require macOS validation.
- No advertising or intermediary download service; editing and creator profile generation are local.
- Safari authentication is optional and may require macOS Full Disk Access. Browser cookies are not exported to a file by the app. See [Privacy](PRIVACY.md) before granting that permission.
- Local logs are stored in `~/Library/Logs/YTD/`. Review them before sharing.
- No automatic update check. Platform access and formats may change. Download only media you are authorized to save.

## Version history

| Version | Highlights |
| --- | --- |
| 3.2.3 | Integrated collapsible sidebar, persistent navigation state, compact settings icon |
| 3.2.1–3.2.2 | More readable overlay sliders, responsive timeline controls, compact navigation |
| 3.2 | Frame-based timeline, creator overlay generator, alpha overlay import, improved diagnostics |
| 3.1–3.1.1 | Combined download and editing workspaces, shared folder, async analysis and verified export |
| 2.8 | Earlier Social Downloader macOS prototype |

Social Studio is the evolution of Social Downloader; this repository retains its original name and history.
