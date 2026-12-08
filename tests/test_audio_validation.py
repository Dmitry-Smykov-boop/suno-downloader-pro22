import tempfile, unittest, wave
from pathlib import Path
from app.audio import inspect_audio

class AudioValidationTests(unittest.TestCase):
    def test_valid_wav(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.wav"
            with wave.open(str(p),"wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\x00\x00"*8000)
            meta=inspect_audio(p,".wav")
            self.assertEqual(meta["format"],"wav")
            self.assertAlmostEqual(meta["duration"],1.0,places=1)
    def test_corrupt_wav(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"bad.wav"; p.write_bytes(b"not wav")
            with self.assertRaises(ValueError): inspect_audio(p,".wav")

    def test_invalid_mp3(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"bad.mp3"; p.write_bytes(b"ID3" + b"not a valid audio stream")
            with self.assertRaises(ValueError): inspect_audio(p,".mp3")
