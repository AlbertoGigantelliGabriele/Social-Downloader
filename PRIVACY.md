# Privacy

Social Studio processes downloads and edits locally. The downloader connects to the selected platform and its media/CDN hosts to retrieve metadata, thumbnails and media. It does not use a third-party download service or include analytics.

The optional Safari sign-in feature invokes yt-dlp's browser-cookie support only after consent for a specific video. This can read cookies from the Safari profile, including other sites. macOS may require Full Disk Access; this is a broad permission. Do not grant it if you do not accept that risk, and revoke it when no longer needed. No cookie file is exported by the application.

The editor reads local media and composes video using local FFmpeg processes. The creator profile photo is copied to `~/Library/Application Support/LocalYTD/creator.png`. The username, CTA and last external overlay path are stored in local preferences. Creator badge generation does not upload those assets or contact a social-media service. Export removes global metadata and chapters; media content itself may still contain personal information.

Preferences and recent completed downloads are stored locally via QSettings, diagnostics in `~/Library/Logs/YTD/`, and partial downloads in `.ytd-partial` within the selected destination. Temporary editing exports are staged in a local `.vertical-edit-*` directory. Logs and history can contain video URLs, titles, paths or error details. Do not publish them without reviewing and redacting personal information.

The installer downloads dependencies from their respective package sources and can retain backups of recognized earlier app versions. It does not upload local creator data or media.

This policy describes the current source distribution, not a third-party security audit.
