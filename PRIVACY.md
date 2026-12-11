# Privacy

Social Downloader processes video downloads locally. It connects to the selected platform and its media/CDN hosts to retrieve metadata, thumbnails and media. It does not use a third-party download service or include analytics.

The optional Safari sign-in feature invokes yt-dlp's browser-cookie support only after consent for a specific video. This can read cookies from the Safari profile, including other sites. macOS may require Full Disk Access; this is a broad permission. Do not grant it if you do not accept that risk, and revoke it when no longer needed. No cookie file is exported by the application.

Preferences and recent completed downloads are stored locally via QSettings, diagnostics in ~/Library/Logs/YTD/, and partial downloads in .ytd-partial within the selected destination. Logs and history can contain video URLs or titles. Do not publish them without reviewing and redacting personal information.

This policy describes the planned beta based on the current source, not a third-party security audit.
