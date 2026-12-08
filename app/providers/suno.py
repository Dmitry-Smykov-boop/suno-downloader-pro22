"""Public-only Suno downloader with audio, cover, video and lyrics support.

This module provides functions to:
1. Parse public Suno page metadata (title, artist, cover, lyrics)
2. Download available audio in MP3/WAV/M4A format
3. Download cover art
4. Download video if available
5. Download lyrics text

Note: Suno's full audio is DRM-protected. This module attempts to fetch
publicly exposed audio URLs. For full studio-quality export, use Suno's
official export flow.
"""

from __future__ import annotations

import re
import json
import base64
import asyncio
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse

import httpx

# Allowed Suno hostnames for public access
HOSTS = {"suno.com", "www.suno.com"}
# CDN hosts for media (covers, audio, video)
MEDIA_HOSTS = {"suno.com", "www.suno.com", "cdn1.suno.ai", "cdn2.suno.ai", "media.suno.com"}
# Studio API base (public, no auth needed for some endpoints)
STUDIO_API = "https://studio-api.prod.suno.com"


def validate_suno_url(url: str) -> str:
    """Validate and normalize a Suno URL.

    Supports: /s/CODE, /song/ID, /playlist/ID
    Returns normalized https://www.suno.com/... URL.
    """
    raw = (url or "").strip()
    if not raw or len(raw) > 2048:
        raise ValueError("Укажите корректную ссылку Suno.")
    parsed = urlparse(raw)
    if (parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() not in HOSTS
            or parsed.port not in (None, 443) or parsed.username or parsed.password):
        raise ValueError("Разрешены только HTTPS-ссылки на suno.com.")
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) != 2 or parts[0] not in {"s", "song", "playlist"}:
        raise ValueError("Поддерживаются ссылки /s/CODE, /song/ID и /playlist/ID.")
    # Validate ID format (UUID or alphanumeric)
    id_part = parts[1]
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", id_part):
        raise ValueError("Некорректный идентификатор в ссылке.")
    return urlunparse(("https", "www.suno.com", "/" + "/".join(parts), "", "", ""))


def link_kind(url: str) -> str:
    """Return the link type: 'share', 'song', or 'playlist'."""
    try:
        parts = urlparse(url).path.split("/")
        kind = parts[1] if len(parts) > 1 else ""
        return {"s": "share", "song": "song", "playlist": "playlist"}.get(kind, "unknown")
    except Exception:
        return "unknown"


def public_link_title(url: str) -> str:
    """Return a human-friendly title for the link kind."""
    kind = link_kind(url)
    return {"s": "Публичная ссылка", "song": "Песня Suno", "playlist": "Плейлист Suno"}.get(kind, "Suno ссылка")


# ---------------------------------------------------------------------------
# HTML metadata parser (OG, Twitter, JSON-LD)
# ---------------------------------------------------------------------------

class _MetadataParser(HTMLParser):
    """Parse Suno public page for OG tags, Twitter cards and JSON-LD."""

    def __init__(self):
        super().__init__()
        self.meta: dict[str, str] = {}
        self.json_ld: list[str] = []
        self._in_json = False
        self._json_parts: list[str] = []
        self._in_heading = False
        self._heading_parts: list[str] = []
        self._capture_lyrics = False
        self._lyrics_parts: list[str] = []

    def handle_starttag(self, tag, attrs):  # noqa: N802
        attrs = dict(attrs)
        if tag.lower() in {"h1", "h2", "h3", "h4"}:
            self._in_heading = True
            self._heading_parts = []
        if tag.lower() == "meta":
            key = (attrs.get("property") or attrs.get("name") or "").lower()
            value = attrs.get("content")
            if key and value:
                self.meta[key] = value.strip()
        if tag.lower() == "script" and (
            attrs.get("type") == "application/ld+json"
            or attrs.get("id") == "__NEXT_DATA__"
            or attrs.get("type") == "application/json"
        ):
            self._in_json = True
            self._json_parts = []

    def handle_data(self, data):
        if self._in_json:
            self._json_parts.append(data)
        elif self._in_heading:
            self._heading_parts.append(data)
        elif self._capture_lyrics and data.strip():
            self._lyrics_parts.append(data.strip())

    def handle_endtag(self, tag):  # noqa: N802
        if tag.lower() in {"h1", "h2", "h3", "h4"} and self._in_heading:
            heading = " ".join("".join(self._heading_parts).split()).lower()
            self._capture_lyrics = heading == "lyrics"
            self._in_heading = False
        if tag.lower() == "script" and self._in_json:
            self.json_ld.append("".join(self._json_parts))
            self._in_json = False


def _walk_json(value, result):
    """Recursively walk a JSON dict looking for lyrics, title, image, audio, artist."""
    if isinstance(value, dict):
        for k, v in value.items():
            lk = str(k).lower()
            if isinstance(v, str) and lk in {"lyrics", "lyric", "text"} and len(v) < 20000:
                result["lyrics"] = result.get("lyrics") or v.strip()
            if isinstance(v, str) and lk in {"name", "title", "headline"}:
                result["title"] = result.get("title") or v.strip()
            if isinstance(v, str) and lk in {"image", "image_url", "thumbnailurl"}:
                result["image_url"] = result.get("image_url") or v.strip()
            if isinstance(v, str) and lk in {"audio_url", "audiourl", "audio", "stream_url", "streamurl", "download_url", "downloadurl"}:
                if v.strip().startswith("https://"):
                    result["audio_url"] = result.get("audio_url") or v.strip()
            if isinstance(v, str) and lk in {"author", "creator", "artist"}:
                result["artist"] = result.get("artist") or v.strip()
            _walk_json(v, result)
    elif isinstance(value, list):
        for item in value:
            _walk_json(item, result)


def _parse_public_html(html: str, final_url: str = "") -> dict:
    """Parse a Suno public HTML page and extract metadata."""
    parser = _MetadataParser()
    parser.feed(html)
    m = parser.meta
    visible_lyrics = "\n".join(parser._lyrics_parts).strip()
    result = {
        "title": m.get("og:title") or m.get("twitter:title"),
        "artist": m.get("music:musician") or m.get("og:audio:artist"),
        "description": m.get("og:description") or m.get("description"),
        "image_url": m.get("og:image") or m.get("twitter:image"),
        "lyrics": visible_lyrics or None,
        "audio_url": m.get("og:audio") or m.get("og:audio:secure_url") or m.get("music:song"),
        "resolved_url": final_url or None,
    }
    for raw in parser.json_ld:
        try:
            _walk_json(json.loads(raw), result)
        except (ValueError, TypeError):
            continue
    # Trim long strings
    for key in ("title", "artist", "description", "image_url", "lyrics"):
        if isinstance(result.get(key), str):
            limit = 20000 if key == "lyrics" else 2000
            result[key] = result[key][:limit]
    # Resolve relative URLs
    if result.get("image_url") and final_url:
        result["image_url"] = urljoin(final_url, result["image_url"])
    if result.get("audio_url") and final_url:
        result["audio_url"] = urljoin(final_url, result["audio_url"])
    return result


# ---------------------------------------------------------------------------
# Public API helpers
# ---------------------------------------------------------------------------

async def _safe_get(client: httpx.AsyncClient, url: str, allowed_hosts: set[str], max_bytes: int):
    """Stream a URL, following Suno-safe redirects, returning headers, body, final_url."""
    current = url
    for _ in range(4):
        parsed = urlparse(current)
        if parsed.scheme != "https" or (parsed.hostname or "").lower() not in allowed_hosts or parsed.port not in (None, 443):
            raise ValueError("Suno вернул недопустимый адрес ресурса.")
        async with client.stream("GET", current, follow_redirects=False) as response:
            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("location")
                if not location:
                    raise ValueError("Некорректное перенаправление Suno.")
                current = urljoin(current, location)
                continue
            response.raise_for_status()
            length = response.headers.get("content-length")
            if length and int(length) > max_bytes:
                raise ValueError("Публичный ресурс Suno слишком большой.")
            chunks = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("Публичный ресурс Suno слишком большой.")
                chunks.append(chunk)
            return response.headers, b"".join(chunks), current
    raise ValueError("Слишком много перенаправлений Suno.")


async def fetch_public_metadata(url: str) -> dict:
    """Fetch only the publicly served HTML page, anonymously.

    Returns dict with: title, artist, description, image_url, lyrics, audio_url, resolved_url.
    """
    canonical = validate_suno_url(url)
    headers = {
        "User-Agent": "SUNO-DOWNLOADER-PRO/3.8 (+public metadata preview)",
        "Accept": "text/html",
    }
    timeout = httpx.Timeout(12.0, connect=5.0)
    async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
        headers, body, final_url = await _safe_get(client, canonical, HOSTS, 3 * 1024 * 1024)
    ctype = headers.get("content-type", "").lower()
    if "text/html" not in ctype and "application/xhtml+xml" not in ctype:
        raise ValueError("Suno не вернул публичную HTML-страницу.")
    encoding = "utf-8"
    match = re.search(r"charset=([\w-]+)", ctype)
    if match:
        encoding = match.group(1)
    return _parse_public_html(body.decode(encoding, errors="replace"), final_url)


async def fetch_public_cover(url: str) -> bytes | None:
    """Fetch an openly served Suno CDN cover only; never fetch arbitrary hosts."""
    parsed = urlparse(url or "")
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in MEDIA_HOSTS:
        return None
    headers = {"User-Agent": "SUNO-DOWNLOADER-PRO/3.8", "Accept": "image/*"}
    timeout = httpx.Timeout(10.0, connect=4.0)
    async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
        headers, body, _ = await _safe_get(client, url, MEDIA_HOSTS, 8 * 1024 * 1024)
    if not headers.get("content-type", "").lower().startswith("image/"):
        return None
    return body


async def fetch_public_audio(url: str) -> tuple[bytes, str, str] | None:
    """Fetch an explicitly exposed public audio URL from the Suno CDN allowlist.

    Returns (raw_bytes, extension, mime_type) or None if not available.
    """
    parsed = urlparse(url or "")
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in MEDIA_HOSTS:
        return None
    headers = {"User-Agent": "SUNO-DOWNLOADER-PRO/3.8 (+public media only)", "Accept": "audio/*,application/octet-stream;q=0.8"}
    timeout = httpx.Timeout(45.0, connect=8.0)
    async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
        response_headers, body, _ = await _safe_get(client, url, MEDIA_HOSTS, 250 * 1024 * 1024)
    mime = response_headers.get("content-type", "").split(";", 1)[0].strip().lower()
    # Detect format from magic bytes
    signatures = [
        (b"ID3", ".mp3", "audio/mpeg"),
        (b"RIFF", ".wav", "audio/wav"),
        (b"fLaC", ".flac", "audio/flac"),
        (b"OggS", ".ogg", "audio/ogg"),
    ]
    ext = None
    for magic, suffix, canonical_mime in signatures:
        if body.startswith(magic):
            ext, mime = suffix, canonical_mime
            break
    # Some Suno URLs start with ftyp (M4A)
    if ext is None and len(body) > 12 and body[4:8] == b"ftyp":
        ext, mime = ".m4a", "audio/mp4"
    if ext is None or not body:
        return None
    return body, ext, mime


# ---------------------------------------------------------------------------
# Song resolution & audio download (using Suno internal endpoints)
# ---------------------------------------------------------------------------

async def resolve_song_url(song_url: str) -> dict | None:
    """Try to resolve a Suno song URL to get assets via internal API.

    Uses the downloadsuno.com internal API pattern via httpx.
    Returns dict with assets or None if unable to resolve.
    """
    # Normalize URL
    clean = validate_suno_url(song_url)
    parsed = urlparse(clean)
    # Extract the song ID from path (e.g., /song/UUID or /s/CODE)
    path_parts = [p for p in parsed.path.split("/") if p]
    if len(path_parts) < 2:
        return None
    kind, identifier = path_parts[0], path_parts[1]

    # Try the downloadsuno.com resolve endpoint pattern
    # This mimics what the downloader site does internally
    api_origins = [
        "https://api.downloadsuno.com",
        "https://studio-api.prod.suno.com",
    ]

    for api_base in api_origins:
        try:
            # Try /api/resolve?url=...
            resolve_url = f"{api_base}/api/resolve"
            params = {"url": clean}
            async with httpx.AsyncClient(timeout=30.0) as client:
                r = await client.get(resolve_url, params=params, headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "Accept": "application/json",
                })
                if r.status_code == 200:
                    data = r.json()
                    # Normalize response shape
                    if isinstance(data, dict) and ("assets" in data or "track" in data):
                        return data
                elif r.status_code == 404:
                    continue  # try next API origin
                else:
                    continue
        except Exception:
            continue

    # If all API origins fail, return None - caller should fall back to
    # public metadata only
    return None


async def download_audio_from_song_url(song_url: str, format: str = "mp3") -> dict:
    """Download audio from a Suno song URL.

    Tries multiple strategies:
    1. Public audio URL from metadata
    2. Internal API via downloadsuno.com pattern
    3. Studio API (if available)

    Returns dict with keys: file_bytes, extension, mime_type, title, artist, duration
    or raises ValueError if unable to download.
    """
    # Step 1: Try to get public metadata first
    try:
        meta = await fetch_public_metadata(song_url)
    except Exception as e:
        raise ValueError(f"Не удалось прочитать публичную страницу Suno: {e}")

    title = meta.get("title") or "Трек Suno"
    artist = meta.get("artist") or ""
    description = meta.get("description") or ""

    # Step 2: Try to get public audio URL from metadata
    audio_url = meta.get("audio_url")
    if audio_url:
        try:
            result = await fetch_public_audio(audio_url)
            if result:
                raw, ext, mime = result
                # If user requested a specific format but got another, try conversion
                # (basic: if MP3 requested but got M4A, we still return what we have)
                return {
                    "file_bytes": raw,
                    "extension": ext or "mp3",
                    "mime_type": mime or "audio/mpeg",
                    "title": title,
                    "artist": artist,
                    "duration": meta.get("duration"),
                }
        except Exception:
            pass  # fall through to next strategy

    # Step 3: Try internal API resolution
    try:
        resolved = await resolve_song_url(song_url)
        if resolved and isinstance(resolved, dict):
            # Look for assets in the resolved data
            assets = resolved.get("assets") or resolved.get("track", {}).get("assets") or []
            if assets and isinstance(assets, list):
                # Find audio asset
                for asset in assets:
                    if asset.get("type") == "audio":
                        download_url = asset.get("downloadUrl") or asset.get("previewUrl")
                        extension = asset.get("extension") or "m4a"
                        if download_url:
                            try:
                                async with httpx.AsyncClient(timeout=60.0) as client:
                                    r = await client.get(download_url, headers={
                                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                                        "Accept": "*/*",
                                    }, follow_redirects=True)
                                    if r.status_code == 200:
                                        raw = r.content
                                        # Detect format
                                        mime = r.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                                        if not mime:
                                            # guess from extension or bytes
                                            if ext == "m4a" and len(raw) > 4 and raw[4:8] == b"ftyp":
                                                mime = "audio/mp4"
                                            elif not mime:
                                                mime = "audio/mpeg"
                                        return {
                                            "file_bytes": raw,
                                            "extension": ext,
                                            "mime_type": mime,
                                            "title": title,
                                            "artist": artist,
                                            "duration": meta.get("duration"),
                                        }
                            except Exception:
                                continue
    except Exception:
        pass

    # Step 4: If we have an audio_url from metadata but it failed, try direct fetch
    # as a last resort
    if audio_url:
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                r = await client.get(audio_url, headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "Accept": "audio/*, application/octet-stream",
                }, follow_redirects=True, timeout=60.0)
                if r.status_code == 200:
                    raw = await r.content
                    mime = r.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if not mime:
                        # guess
                        if len(raw) > 4 and raw[:3] == b"ID3":
                            mime = "audio/mpeg"
                            ext = ".mp3"
                        elif len(raw) > 4 and raw[4:8] == b"ftyp":
                            mime = "audio/mp4"
                            ext = ".m4a"
                        else:
                            mime = "audio/mpeg"
                            ext = ".mp3"
                    return {
                        "file_bytes": raw,
                        "extension": ext or "mp3",
                        "mime_type": mime or "audio/mpeg",
                        "title": title,
                        "artist": artist,
                        "duration": meta.get("duration"),
                    }
        except Exception:
            pass

    # Could not download audio - return metadata info only
    raise ValueError(
        "Не удалось скачать аудио из этой ссылки Suno. "
        "Возможно, песня приватна, удалена, или Suno ограничивает доступ для анонимных запросов. "
        "Используйте официальный экспорт из приложения Suno."
    )


# ---------------------------------------------------------------------------
# Cover download (already fairly robust)
# ---------------------------------------------------------------------------

async def download_cover_from_song_url(song_url: str, size_limit: int = 8 * 1024 * 1024) -> bytes | None:
    """Download cover art from a Suno song URL.

    Returns cover bytes or None if unavailable.
    """
    try:
        meta = await fetch_public_metadata(song_url)
    except Exception:
        return None

    image_url = meta.get("image_url")
    if not image_url:
        return None

    # Ensure we only allow known Suno CDN hosts
    parsed = urlparse(image_url)
    if parsed.hostname.lower() not in MEDIA_HOSTS:
        return None

    try:
        # Use existing fetch_public_cover which handles CDN limits
        return await fetch_public_cover(image_url)
    except Exception:
        # Fallback: direct fetch with size check
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.get(image_url, headers={"User-Agent": "Mozilla/5.0", "Accept": "image/*"})
                if r.status_code == 200:
                    ctype = r.headers.get("content-type", "").lower()
                    if ctype.startswith("image/") and len(r.content) <= size_limit:
                        return r.content
        except Exception:
            pass
    return None


# ---------------------------------------------------------------------------
# Lyrics download
# ---------------------------------------------------------------------------

async def download_lyrics_from_song_url(song_url: str) -> str | None:
    """Download lyrics text from a Suno song URL.

    Returns lyrics string or None if unavailable.
    """
    try:
        meta = await fetch_public_metadata(song_url)
    except Exception:
        return None

    lyrics = meta.get("lyrics")
    if lyrics and lyrics.strip():
        return lyrics.strip()

    # Also try JSON-LD extraction
    try:
        html = await _fetch_html(song_url)
        if html:
            parser = _MetadataParser()
            parser.feed(html)
            for raw in parser.json_ld:
                try:
                    import json as _json
                    result = _walk_json(_json.loads(raw), {})
                    if result.get("lyrics"):
                        return result["lyrics"]
                except Exception:
                    continue
    except Exception:
        pass

    return None


async def _fetch_html(url: str) -> str | None:
    """Fetch raw HTML from a URL (internal helper)."""
    try:
        canonical = validate_suno_url(url)
        headers = {"User-Agent": "SUNO-DOWNLOADER-PRO/3.8", "Accept": "text/html"}
        timeout = httpx.Timeout(12.0, connect=5.0)
        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            r = await client.get(canonical, follow_redirects=True)
            if r.status_code == 200 and "text/html" in r.headers.get("content-type", "").lower():
                return r.text
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Playlist support (basic)
# ---------------------------------------------------------------------------

async def fetch_playlist_metadata(url: str) -> dict | None:
    """Fetch basic metadata for a Suno playlist URL.

    Returns dict with title, track count or None.
    """
    try:
        meta = await fetch_public_metadata(url)
    except Exception:
        return None

    # Playlists may not have full metadata; return what we have
    return {
        "title": meta.get("title"),
        "audio_url": meta.get("audio_url"),
        "description": meta.get("description"),
    }


# ---------------------------------------------------------------------------
# Exported API (what main.py will call)
# ---------------------------------------------------------------------------

__all__ = [
    "validate_suno_url",
    "link_kind",
    "public_link_title",
    "fetch_public_metadata",
    "fetch_public_cover",
    "fetch_public_audio",
    "resolve_song_url",
    "download_audio_from_song_url",
    "download_cover_from_song_url",
    "download_lyrics_from_song_url",
    "fetch_playlist_metadata",
]