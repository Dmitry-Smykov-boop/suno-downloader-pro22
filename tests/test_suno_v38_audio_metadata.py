from app.providers.suno import parse_public_html, validate_suno_url


def test_public_audio_url_is_read_from_explicit_og_metadata():
    html = '''<html><head>
      <meta property="og:title" content="Public track" />
      <meta property="og:audio" content="https://cdn1.suno.ai/audio/test.mp3" />
    </head></html>'''
    data = parse_public_html(html, "https://www.suno.com/song/abc123")
    assert data["title"] == "Public track"
    assert data["audio_url"] == "https://cdn1.suno.ai/audio/test.mp3"


def test_json_audio_url_is_read_from_public_page_data():
    html = '''<script type="application/ld+json">{"audio_url":"https://cdn2.suno.ai/a/test.m4a"}</script>'''
    data = parse_public_html(html, "https://www.suno.com/song/abc123")
    assert data["audio_url"] == "https://cdn2.suno.ai/a/test.m4a"


def test_suno_link_validation_remains_restricted_to_suno():
    assert validate_suno_url("https://suno.com/s/abc123").startswith("https://www.suno.com/s/")
