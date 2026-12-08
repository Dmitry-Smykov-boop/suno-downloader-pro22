"""Safe provider boundary.

Only public URL validation and metadata placeholders live here. Do not scrape private
endpoints, reuse session cookies, bypass access controls, or fetch hidden media URLs.
A future adapter must use a documented, authorized provider API.
"""
from urllib.parse import urlparse
ALLOWED_HOSTS = {"suno.com", "www.suno.com"}
def validate_suno_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_HOSTS:
        raise ValueError("Разрешены только HTTPS-ссылки на suno.com.")
    if not parsed.path.startswith(("/song/", "/playlist/")):
        raise ValueError("Ожидается публичная ссылка на песню или плейлист Suno.")
    return url.strip()
def public_link_title(url: str) -> str:
    return "Suno track — add exported audio"
