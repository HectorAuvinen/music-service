import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fastapi.testclient import TestClient
from pydantic import ValidationError

from music_service.main import create_app
from music_service.public import create_public_app
from music_service.score import TabScore, score_to_ascii


class ScoreTests(TestCase):
    def test_validation(self):
        for note in [
            {"step": 64, "string": 0, "fret": 0},
            {"step": 0, "string": 4, "fret": 0},
            {"step": 0, "string": 0, "fret": 25},
        ]:
            with self.assertRaises(ValidationError):
                TabScore(notes=[note])
        with self.assertRaises(ValidationError):
            TabScore(notes=[{"step": 0, "string": 0, "fret": 1, "duration": 3},
                            {"step": 2, "string": 0, "fret": 2}])
        with self.assertRaises(ValidationError):
            TabScore(bars=256, beats_per_bar=12)

    def test_score_save_metadata_publish_and_legacy_edit(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        admin = self.enterContext(TestClient(create_app(root / "db.sqlite3", lambda _: b"recording")))
        public = self.enterContext(TestClient(create_public_app(root / "published")))
        song = admin.post("/api/songs", json={"title": "Exercise", "bass_tab": "Old tab"}).json()
        path = f"/songs/{song['id']}"
        api = f"/api{path}"
        score = TabScore(tuning=["G2", "D2", "A1", "E1", "B0"], notes=[
            {"step": 0, "string": 4, "fret": 12, "duration": 2},
            {"step": 2, "string": 3, "fret": "x"},
        ])
        self.assertEqual(admin.post(path + "/score", data={"score_json": score.model_dump_json()}).status_code, 200)
        self.assertIn("score-editor.js", admin.get(path).text)
        self.assertIn('"fret": 12', admin.get(path).text)
        self.assertEqual(admin.get(api).json()["bass_tab"], score_to_ascii(score))
        self.assertIn("B0|12-~~~", score_to_ascii(score))
        self.assertEqual(admin.post(path+"/metadata", data={"title": "Renamed", "artist": "Me"}).status_code, 200)
        self.assertIn('"fret": 12', admin.get(path).text)
        self.assertEqual(admin.put(api+"/publication", json={"rights_confirmed": True}).status_code, 200)
        published = public.get(f"/music/{song['id']}/").text
        self.assertIn("B0|12-~~~", published)
        self.assertNotIn("score-editor.js", published)
        self.assertEqual(admin.post(path+"/score", data={"score_json": json.dumps({"notes": [{"step": 0, "string": 0, "fret": 99}]})}).status_code, 422)
        self.assertIn('"fret": 12', admin.get(path).text)
        admin.post(path, data={"title": "Renamed", "artist": "Me", "bass_tab": "New plain text"})
        self.assertIn('id="score-data">null', admin.get(path).text)
        self.assertIn("B0|12-~~~", public.get(f"/music/{song['id']}/").text)
