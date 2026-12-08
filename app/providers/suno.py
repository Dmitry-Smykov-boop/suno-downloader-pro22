"""Public-only Suno page metadata reader. No cookies, hidden APIs or media bypass."""
from __future__ import annotations

from html.parser import HTMLParser
import json
import re
from urllib.parse import urljoin, urlparse, urlunparse

import httpx

HOSTS = {"suno.com", "www.suno.com"}
MEDIA_HOSTS = {"suno.com", "www.suno.com", "cdn1.suno.ai", "cdn2.suno.ai"}
ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,128}$")
MAX_HTML = 3 * 1024 * 1024


def validate_suno_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw or len(raw) > 2048:
        raise ValueError("Укажите корректную ссылку Suno.")
    parsed = urlparse(raw)
    if (parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() not in HOSTS
            or parsed.port not in (None, 443) or parsed.username or parsed.password):
        raise ValueError("Разрешены только HTTPS-ссылки на suno.com.")
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) != 2 or parts[0] not in {"s", "song", "playlist"} or not ID_RE.fullmatch(parts[1]):
        raise ValueError("Поддерживаются ссылки /s/CODE, /song/ID и /playlist/ID с корректным идентификатором.")
    return urlunparse(("https", "www.suno.com", "/" + "/".join(parts), "", "", ""))


def public_link_title(url: str) -> str:
    kind = urlparse(url).path.split("/")[1]
    return "Плейлист Suno" if kind == "playlist" else "Трек Suno"


def link_kind(url: str) -> str:
    return {"s": "share", "song": "song", "playlist": "playlist"}[urlparse(url).path.split("/")[1]]


class _MetadataParser(HTMLParser):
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

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag.lower() in {"h1", "h2", "h3", "h4"}:
            self._in_heading = True
            self._heading_parts = []
        if tag.lower() == "meta":
            key = (attrs.get("property") or attrs.get("name") or "").lower()
            value = attrs.get("content")
            if key and value:
                self.meta[key] = value.strip()
        if tag.lower() == "script" and (attrs.get("type") == "application/ld+json"
                or attrs.get("id") == "__NEXT_DATA__" or attrs.get("type") == "application/json"):
            self._in_json = True
            self._json_parts = []

    def handle_data(self, data):
        if self._in_json:
            self._json_parts.append(data)
        elif self._in_heading:
            self._heading_parts.append(data)
        elif self._capture_lyrics and data.strip():
            self._lyrics_parts.append(data.strip())

    def handle_endtag(self, tag):
        if tag.lower() in {"h1", "h2", "h3", "h4"} and self._in_heading:
            heading = " ".join("".join(self._heading_parts).split()).lower()
            self._capture_lyrics = heading == "lyrics"
            self._in_heading = False
        if tag.lower() == "script" and self._in_json:
            self.json_ld.append("".join(self._json_parts))
            self._in_json = False


def _walk_json(value, result):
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


def parse_public_html(html: str, final_url: str = "") -> dict:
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
    for key in ("title", "artist", "description", "image_url", "lyrics"):
        if isinstance(result.get(key), str):
            result[key] = result[key][:20000 if key == "lyrics" else 2000]
    if result.get("image_url") and final_url:
        result["image_url"] = urljoin(final_url, result["image_url"])
    if result.get("audio_url") and final_url:
        result["audio_url"] = urljoin(final_url, result["audio_url"])
    return result


async def _safe_get(client: httpx.AsyncClient, url: str, allowed_hosts: set[str], max_bytes: int):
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
    """Fetch only the publicly served HTML page, anonymously."""
    canonical = validate_suno_url(url)
    headers = {"User-Agent": "SUNO-DOWNLOADER-PRO/3.7 (+public metadata preview)", "Accept": "text/html"}
    timeout = httpx.Timeout(12.0, connect=5.0)
    async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
        headers, body, final_url = await _safe_get(client, canonical, HOSTS, MAX_HTML)
    ctype = headers.get("content-type", "").lower()
    if "text/html" not in ctype and "application/xhtml+xml" not in ctype:
        raise ValueError("Suno не вернул публичную HTML-страницу.")
    encoding = "utf-8"
    match = re.search(r"charset=([\w-]+)", ctype)
    if match:
        encoding = match.group(1)
    return parse_public_html(body.decode(encoding, errors="replace"), final_url)


async def fetch_public_cover(url: str) -> bytes | None:
    """Fetch an openly served Suno CDN cover only; never fetch arbitrary hosts."""
    parsed = urlparse(url or "")
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in MEDIA_HOSTS:
        return None
    headers = {"User-Agent": "SUNO-DOWNLOADER-PRO/3.7", "Accept": "image/*"}
    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=4.0), headers=headers) as client:
        headers, body, _ = await _safe_get(client, url, MEDIA_HOSTS, 8 * 1024 * 1024)
    if not headers.get("content-type", "").lower().startswith("image/"):
        return None
    return body


async def fetch_public_audio(url: str) -> tuple[bytes, str, str]:
    """Fetch an explicitly exposed public audio URL from the limited Suno CDN allowlist."""
    parsed = urlparse(url or "")
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in MEDIA_HOSTS:
        raise ValueError("Публичный аудиоадрес отсутствует или находится вне разрешённого CDN Suno.")
    headers = {"User-Agent": "SUNO-DOWNLOADER-PRO/3.8 (+public media only)", "Accept": "audio/*,application/octet-stream;q=0.8"}
    async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=8.0), headers=headers) as client:
        response_headers, body, final_url = await _safe_get(client, url, MEDIA_HOSTS, 250 * 1024 * 1024)
    mime = response_headers.get("content-type", "").split(";", 1)[0].strip().lower()
    signatures = [(b"ID3", ".mp3", "audio/mpeg"), (b"RIFF", ".wav", "audio/wav"), (b"fLaC", ".flac", "audio/flac"), (b"OggS", ".ogg", "audio/ogg")]
    ext = None
    for magic, suffix, canonical_mime in signatures:
        if body.startswith(magic):
            ext, mime = suffix, canonical_mime
            break
    if ext is None and len(body) > 12 and body[4:8] == b"ftyp":
        ext, mime = ".m4a", "audio/mp4"
    if ext is None or not body:
        raise ValueError("CDN не вернул распознаваемый аудиофайл. Оригинал не был скачан.")
    return body, ext, mime
