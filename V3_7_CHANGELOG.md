# SUNO DOWNLOADER PRO V3.7

## Public-only Suno metadata
- Added anonymous public HTML metadata preview at `GET /api/suno/preview?url=...`.
- Added public-page extraction for Open Graph/Twitter metadata and publicly embedded JSON-LD text fields.
- Added optional public cover retrieval from allowlisted Suno CDN hosts; image content is validated and normalized before storage.
- Link import now enriches title, artist, description/tags, lyrics and cover when the public page exposes them. Manual title/artist/cover overrides remain supported.
- Added browser-side link preview before saving.
- API link creation uses the same public metadata enrichment.

## Safety boundaries
- No Suno cookies, account credentials, hidden/private API calls, CAPTCHA automation, download quota bypass or authenticated media scraping.
- A public song page is not treated as an audio file. Audio download is enabled only for audio files already stored through permitted user import / official export.
- Redirects and cover URLs are restricted to HTTPS Suno page/CDN hosts; response size and image format/dimensions are bounded.

## Deployment
- Added `httpx==0.28.1` for anonymous public HTML retrieval.
- No database migration required; existing Track fields store lyrics, tags, artist and cover.
