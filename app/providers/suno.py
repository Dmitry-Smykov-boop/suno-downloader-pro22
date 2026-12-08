"""Safe provider boundary for public Suno links.

This module only validates public links and builds library metadata. It does not
fetch pages, call private endpoints, reuse cookies, bypass access controls or
resolve hidden media URLs. Audio is added through the user's official Suno export
or their own files.

Accepted forms (HTTPS only, host exactly suno.com or www.suno.com):
    https://suno.com/s/SHARE_CODE            (short share link)
    https://www.suno.com/s/SHARE_CODE
    https://suno.com/song/SONG_ID
    https://suno.com/playlist/PLAYLIST_ID
"""
import re
from urllib.parse import urlsplit

ALLOWED_HOSTS = frozenset({"suno.com", "www.suno.com"})
ALLOWED_ROUTES = {"s": "share", "song": "song", "playlist": "playlist"}
MAX_URL_LENGTH = 2000
# Identifiers are URL path tokens: letters, digits, underscore, hyphen.
_ID_RE = re.compile(r"[A-Za-z0-9_-]{3,128}")

KIND_TITLES = {
    "share": "Ссылка Suno",
    "song": "Трек Suno",
    "playlist": "Плейлист Suno",
}


def parse_suno_url(url: str) -> tuple[str, str, str, str]:
    """Validate a public Suno link.

    Returns (host, route, kind, identifier), e.g. ("suno.com", "s", "share", "abc123").
    Raises ValueError with a user-facing
    Russian message for empty, non-HTTPS, foreign-domain or malformed links.
    """
    value = (url or "").strip()
    if not value:
        raise ValueError("Вставьте публичную ссылку Suno.")
    if len(value) > MAX_URL_LENGTH:
        raise ValueError("Ссылка слишком длинная.")
    try:
        parsed = urlsplit(value)
    except ValueError:
        raise ValueError("Не удалось разобрать ссылку.")

    if parsed.scheme.lower() != "https":
        raise ValueError("Разрешены только HTTPS-ссылки на suno.com.")
    # netloc must be exactly a whitelisted host: no userinfo (user@host), no port.
    host = parsed.netloc.lower()
    if host not in ALLOWED_HOSTS:
        raise ValueError("Разрешены только ссылки на suno.com и www.suno.com.")

    segments = [part for part in parsed.path.split("/") if part]
    if len(segments) != 2 or segments[0] not in ALLOWED_ROUTES:
        raise ValueError(
            "Ожидается публичная ссылка на песню или плейлист Suno: "
            "/s/..., /song/... или /playlist/..."
        )
    route, identifier = segments
    if not _ID_RE.fullmatch(identifier):
        raise ValueError("В ссылке Suno не найден корректный идентификатор.")
    return host, route, ALLOWED_ROUTES[route], identifier


def validate_suno_url(url: str) -> str:
    """Return the canonical public URL (no query or fragment) or raise ValueError."""
    host, route, _kind, identifier = parse_suno_url(url)
    return f"https://{host}/{route}/{identifier}"


def public_link_title(url: str) -> str:
    """Title for a saved link card. Never requires fetching Suno."""
    *_, kind, _identifier = parse_suno_url(url)
    return KIND_TITLES[kind]
