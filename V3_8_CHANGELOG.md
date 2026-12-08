# V3.8 — Complete Asset Downloader

- Added an anonymous public-page audio resolver. It only attempts a media URL explicitly exposed in public HTML/JSON metadata and only fetches from the existing Suno CDN allowlist.
- Added audio signature and MIME detection for MP3, WAV, M4A, FLAC and OGG originals. No format conversion is claimed or performed.
- Added per-track Complete Asset Pack ZIP containing available audio, cover, lyrics, `metadata.json` and `tracks.csv`. Missing assets are omitted and recorded in metadata.
- Added UI controls to attempt public audio resolution and download the asset pack.
- No Suno cookies, private endpoints, authentication bypass, subscription-limit bypass or anti-bot circumvention.

## Important limitation
A Suno share URL is not itself an audio file. If anonymous public page HTML does not expose a direct public audio URL, the resolver reports that audio is unavailable and the user must attach an authorized export. This build does not claim that every Suno link can be downloaded.
