import pytest
from app.providers.suno import validate_suno_url, parse_public_html, fetch_public_cover


def test_share_link_normalizes_without_query():
    assert validate_suno_url('https://suno.com/s/ABC123?sh=token') == 'https://www.suno.com/s/ABC123'


def test_rejects_non_suno_and_http():
    with pytest.raises(ValueError):
        validate_suno_url('http://suno.com/s/ABC123')
    with pytest.raises(ValueError):
        validate_suno_url('https://evil.example/s/ABC123')


def test_parse_open_graph_and_public_lyrics():
    html = '''<html><head>
      <meta property="og:title" content="Public Song">
      <meta property="og:image" content="https://cdn1.suno.ai/cover.png">
      <meta property="music:musician" content="Artist">
      <script type="application/ld+json">{"@type":"MusicRecording","lyrics":"[Verse] Public lyrics"}</script>
    </head></html>'''
    data = parse_public_html(html, 'https://www.suno.com/song/ABC123')
    assert data['title'] == 'Public Song'
    assert data['artist'] == 'Artist'
    assert data['image_url'] == 'https://cdn1.suno.ai/cover.png'
    assert data['lyrics'] == '[Verse] Public lyrics'


@pytest.mark.asyncio
async def test_cover_rejects_untrusted_host():
    assert await fetch_public_cover('https://evil.example/cover.png') is None


def test_parse_visible_public_lyrics_section():
    html = "<html><h3>Lyrics</h3><div><p>Куплет 1:</p><p>Новый год приходит к нам.</p></div><h3>Styles</h3><p>club dance</p></html>"
    data = parse_public_html(html, "https://www.suno.com/song/ABC123")
    assert "Куплет 1:" in data["lyrics"]
    assert "Новый год приходит к нам." in data["lyrics"]
    assert "club dance" not in data["lyrics"]
