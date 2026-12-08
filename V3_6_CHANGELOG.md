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


## V3.6.1 — Official Suno export handoff
- Added an explicit "Open Suno for official WAV" action on link-only track cards.
- Added `/tracks/{id}/official-export`, which validates the stored Suno URL and redirects to the official public song page.
- Added API metadata `official_export_url` and `official_export_page`; these are Suno page links, never direct audio URLs.
- Clarified the workflow: download WAV in Suno (where the account/track offers it), then upload/attach the exported file to the library.
- No scraping, hidden API, cookies, stream ripping, media decryption, or access-control bypass is implemented.
