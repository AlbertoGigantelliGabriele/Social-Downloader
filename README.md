# Social Downloader for macOS

Download videos from YouTube, Instagram and TikTok with a clean, native-inspired macOS interface. No ads or intermediary download websites.

[**Download releases**](https://github.com/AlbertoGigantelliGabriele/Social-Downloader/releases) · [Privacy](PRIVACY.md)

![Social Downloader — dark mode, media preview, format selection and completed download](docs/interface-preview.svg)

*Illustrative preview based on the working macOS interface. Demo video and metadata are fictional; the current interface is in Italian.*

## Features

- Original-quality downloads without unnecessary re-encoding.
- MP4 mode for iMovie compatibility, subject to available formats.
- Audio-only M4A mode.
- Video previews and available quality selection.
- Download queue, history and completion notifications.
- Light, dark and system appearance.
- Automatic retries, partial download recovery when supported, and final file checks.
- Optional Safari authentication for Instagram and TikTok when sign-in is required.

## Download and installation

The first public Apple Silicon beta is being prepared. **No installable DMG has been published yet.** Check [Releases](https://github.com/AlbertoGigantelliGabriele/Social-Downloader/releases) for availability.

The planned distribution is a self-contained macOS application with runtime dependencies bundled, so end users will not need Python, PyCharm or Homebrew.

Once the DMG is available:

1. Download the Apple Silicon DMG from Releases.
2. Open it and drag Social Downloader into Applications.
3. Launch Social Downloader.

The initial beta is expected to be unsigned or not notarized by Apple. Only open software from a source you trust; never disable Gatekeeper globally.

## Privacy and responsible use

Downloads are processed locally, with no intermediary download service. Optional Safari authentication is requested explicitly when Instagram or TikTok requires sign-in. Reading Safari cookies may involve cookies from other sites and macOS Full Disk Access, a broad optional permission. Revoke it when no longer needed. No cookie exports or credentials should be shared.

See the [privacy information](PRIVACY.md) for details.

Only download content you are authorized to save and respect applicable law and platform terms.

## Project status and roadmap

- Local macOS prototype tested with real social-media downloads.
- Public Apple Silicon beta: packaging and compatibility testing pending.
- Third-party distribution licenses and notices: review pending.
- English interface and Apple notarization: possible future improvements.

Platform access, quality and authentication requirements can change. Compatibility across Macs and media formats is not yet established. Source code, build instructions and third-party notices will accompany the release.
