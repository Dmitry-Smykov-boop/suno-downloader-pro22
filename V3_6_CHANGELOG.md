# SUNO DOWNLOADER PRO V3.6

## Added
- Public Suno URL validation and canonicalization for `/s/`, `/song/`, `/playlist/`.
- Link-only track cards are retained when no authorized audio file is available.
- MP3/WAV importer validates file content, extracts duration and available title/artist metadata, and reads embedded MP3 cover art.
- Attach an uploaded MP3/WAV to an existing link card.
- JSON API for link creation, audio upload, attachment, library listing, track details, download, admin update and admin deletion.
- Optional S3-compatible media storage using `S3_BUCKET` and `S3_ENDPOINT_URL`.
- Track audio format, duration and storage backend metadata in `suno_app.tracks`.
- Administrative write operations require `X-Admin-Token`; anonymous visitors cannot edit/delete.

## Security / compatibility
- No Suno cookies, session tokens, hidden API endpoints, DRM bypass or media URL guessing are used.
- Public Suno URLs are stored as links, never treated as MP3 URLs.
- Existing legacy uploads and ZIP importer are retained.
- Migration `0004_audio_library` is additive and scoped to `suno_app`.
- No `public.*` table is created, modified or deleted.
