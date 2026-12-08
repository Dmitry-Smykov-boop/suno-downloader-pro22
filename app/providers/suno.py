"""Public Suno URL parser; deliberately does not resolve or fetch private media."""
from urllib.parse import urlparse, urlunparse
import re
HOSTS = {"suno.com", "www.suno.com"}
ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,128}$")
def validate_suno_url(url: str) -> str:
    raw=(url or "").strip()
    if not raw or len(raw)>2048: raise ValueError("Укажите корректную ссылку Suno.")
    parsed=urlparse(raw)
    if parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() not in HOSTS or parsed.port not in (None,443) or parsed.username or parsed.password:
        raise ValueError("Разрешены только HTTPS-ссылки на suno.com.")
    parts=[p for p in parsed.path.split("/") if p]
    if len(parts)!=2 or parts[0] not in {"s","song","playlist"} or not ID_RE.fullmatch(parts[1]):
        raise ValueError("Поддерживаются ссылки /s/CODE, /song/ID и /playlist/ID с корректным идентификатором.")
    # Keep query/fragment-free canonical URL; do not imply it is a media URL.
    return urlunparse(("https","www.suno.com","/"+"/".join(parts),"","",""))
def public_link_title(url: str) -> str:
    kind=urlparse(url).path.split("/")[1]
    return "Плейлист Suno" if kind=="playlist" else "Трек Suno"
def link_kind(url: str) -> str:
    return {"s":"share","song":"song","playlist":"playlist"}[urlparse(url).path.split("/")[1]]
