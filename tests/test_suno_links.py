import pytest

from app.providers.suno import validate_suno_url, public_link_title, parse_suno_url


VALID = [
    ("https://suno.com/s/rBxATpXHmIgS1flX", "https://suno.com/s/rBxATpXHmIgS1flX", "Ссылка Suno"),
    ("https://www.suno.com/s/rBxATpXHmIgS1flX", "https://www.suno.com/s/rBxATpXHmIgS1flX", "Ссылка Suno"),
    ("  https://suno.com/s/rBxATpXHmIgS1flX/  ", "https://suno.com/s/rBxATpXHmIgS1flX", "Ссылка Suno"),
    ("https://suno.com/song/3f1c2a9e-1111-4222-8333-944455556666", "https://suno.com/song/3f1c2a9e-1111-4222-8333-944455556666", "Трек Suno"),
    ("https://www.suno.com/song/abc_DEF-123", "https://www.suno.com/song/abc_DEF-123", "Трек Suno"),
    ("https://suno.com/playlist/pl_123456", "https://suno.com/playlist/pl_123456", "Плейлист Suno"),
    ("https://suno.com/song/abc123?utm_source=share#x", "https://suno.com/song/abc123", "Трек Suno"),
]

INVALID = [
    "",
    "   ",
    "http://suno.com/s/rBxATpXHmIgS1flX",          # not HTTPS
    "suno.com/s/rBxATpXHmIgS1flX",                 # no scheme
    "https://example.com/s/rBxATpXHmIgS1flX",      # foreign domain
    "https://suno.com.evil.example/s/rBxATpXHmIgS1flX",
    "https://evil.example/?https://suno.com/s/abc123",
    "https://suno.com@evil.example/s/abc123",      # userinfo trick
    "https://suno.com:8443/s/abc123",              # explicit port
    "https://m.suno.com/s/abc123",                 # host not on whitelist
    "https://suno.com/s/",                         # empty identifier
    "https://suno.com/song/",
    "https://suno.com/playlist",
    "https://suno.com/",
    "https://suno.com/profile/someone",            # unsupported route
    "https://suno.com/s/ab",                       # identifier too short
    "https://suno.com/s/abc/def",                  # extra segment
    "https://suno.com/s/bad%20id",                 # illegal characters
    "https://suno.com/s/<script>",
    "x" * 2100,
]


@pytest.mark.parametrize("raw,expected,_title", VALID)
def test_accepts_public_suno_links(raw, expected, _title):
    assert validate_suno_url(raw) == expected


@pytest.mark.parametrize("raw,_expected,title", VALID)
def test_titles_do_not_need_network(raw, _expected, title):
    assert public_link_title(raw) == title


@pytest.mark.parametrize("raw", INVALID)
def test_rejects_invalid_links(raw):
    with pytest.raises(ValueError):
        validate_suno_url(raw)


def test_short_link_is_reported_as_share_kind():
    assert parse_suno_url("https://suno.com/s/rBxATpXHmIgS1flX") == (
        "suno.com", "s", "share", "rBxATpXHmIgS1flX",
    )
