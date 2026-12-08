import unittest
from app.providers.suno import validate_suno_url, link_kind

class SunoUrlTests(unittest.TestCase):
    def test_short_share_link(self):
        value=validate_suno_url("https://suno.com/s/ABC_123?si=tracking")
        self.assertEqual(value,"https://www.suno.com/s/ABC_123")
        self.assertEqual(link_kind(value),"share")
    def test_song_and_playlist(self):
        self.assertEqual(link_kind(validate_suno_url("https://www.suno.com/song/abc-123")),"song")
        self.assertEqual(link_kind(validate_suno_url("https://suno.com/playlist/playlist_123")),"playlist")
    def test_rejects_bad_inputs(self):
        for value in ("http://suno.com/song/abc123","https://evil.com/song/abc123",
                      "https://suno.com/song/","https://suno.com/profile/abc123",
                      "https://suno.com:444/song/abc123"):
            with self.assertRaises(ValueError): validate_suno_url(value)
