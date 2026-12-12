# Privacy

Social Studio processes downloads and edits locally. The downloader contacts the selected platform and media/CDN hosts to retrieve metadata, thumbnails and media. It does not use a third-party download service or include analytics.

Optional Safari authentication invokes yt-dlp's browser-cookie support only after consent for a specific video. It can read cookies from the Safari profile, including other sites. macOS may require Full Disk Access, a broad permission. Do not grant it if you do not accept that risk; revoke it when no longer needed. No cookie file is exported by the application.

The editor reads local media and uses Qt and FFmpeg for playback and composition. The generic `assets/seguimi.zip` animation base contains no bundled personal profile. Creator artwork is generated locally. Your profile photo is copied to `~/Library/Application Support/LocalYTD/creator.png`; profile text and external overlay paths are kept in local preferences. Generated frames are stored in `CacheSeguimi`.

Under `~/Library/Application Support/LocalYTD/`, `config.json` stores explicit editing defaults, `ultimo_seguimi.json` stores the last personalized Follow settings, and `Bozze/` stores source-specific drafts and recovery copies. Drafts contain local source paths and editing settings. Deleting a draft removes its recovery copies, not the original media or exports. Backups of recognized old app bundles can be retained in `Backups/` by the installer.

Recent completed downloads and preferences use QSettings. Logs are in `~/Library/Logs/YTD/`; partial downloads are kept in `.ytd-partial` and temporary editing exports in `.vertical-edit-*` directories within the chosen destination. Logs, drafts and history can contain paths, URLs, titles and error details. Review them before sharing. Export removes global metadata and chapters, but the media itself can still contain personal information.

The installer downloads dependencies from their respective package sources. No creator profile or local media is uploaded by the app. This policy describes the current source distribution, not an independent security audit.

## Optional screen recording

Screen recording is explicitly started by the user. It captures the selected screen rectangle and, if enabled, system audio (which may include other applications). No microphone capture or network upload is performed. Recordings are stored in the shared local destination and listed in local history. macOS may request Screen & System Audio Recording permission; it can be revoked in System Settings. Incomplete recordings may be retained in a hidden staging folder in the destination for recovery.
