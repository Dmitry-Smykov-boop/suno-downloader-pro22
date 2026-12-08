import io, json, zipfile, unittest
from app.export_import import read_records, indexes, match, mapped

class ExportImportTests(unittest.TestCase):
    def test_metadata_is_matched_to_audio_filename(self):
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,"w") as zf:
            zf.writestr("audio/clip-abc.mp3",b"audio")
            zf.writestr("catalog.json",json.dumps({"songs":[{"id":"clip-abc","title":"Demo","artist":"Artist","lyrics":"Line one","tags":["pop","dance"]}]}))
        stream.seek(0)
        with zipfile.ZipFile(stream) as zf:
            records=read_records(zf); ids,titles=indexes(records); row=match("clip-abc.mp3",ids,titles)
            self.assertEqual(mapped(row)["title"],"Demo")
            self.assertEqual(mapped(row)["lyrics"],"Line one")
            self.assertEqual(mapped(row)["tags"],"pop, dance")

if __name__=="__main__": unittest.main()
