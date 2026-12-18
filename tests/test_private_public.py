import io
import json
import sqlite3
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from music_service.main import create_app
from music_service.public import create_public_app


def wav_bytes() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(8000)
        file.writeframes(b"\0" * 800)
    return buffer.getvalue()


class PrivatePublicTests(TestCase):
    def setUp(self) -> None:
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.database = self.directory / "music.sqlite3"
        self.audio = self.directory / "private-audio"
        self.snapshot = self.directory / "public-only"
        self.admin = self.enterContext(TestClient(create_app(
            self.database, lambda _: b"private-clip",
            audio_dir=self.audio, public_dir=self.snapshot,
            admin_user="test-admin", admin_password="test-password",
        )))
        self.admin.auth = ("test-admin", "test-password")
        self.public = self.enterContext(TestClient(create_public_app(self.snapshot)))
        self.song = self.admin.post("/api/songs", json={
            "title": "Original exercise", "artist": "Test",
            "bass_tab": "[00:00.000]\nE|--3--|\n[00:02.500]\n<script>alert(1)</script>",
        }).json()
        self.path = f"/api/songs/{self.song['id']}"
        self.page = f"/music/{self.song['id']}/"

    def test_authentication_and_cross_origin(self):
        other = self.enterContext(TestClient(create_app(self.directory / "other.sqlite3", lambda _: b"a",
            admin_password="secret")))
        self.assertEqual(other.get("/").status_code, 401)
        self.assertEqual(other.get("/docs").status_code, 401)
        self.assertEqual(other.get("/healthz").status_code, 200)
        self.assertEqual(other.get(f"{self.path}/track/audio").status_code, 401)
        self.assertEqual(self.admin.post("/api/songs", json={"title": "blocked"},
            headers={"Origin": "https://evil.example"}).status_code, 403)
        self.assertEqual(self.admin.post("/api/songs", json={"title": "blocked"},
            headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        self.assertEqual(self.admin.get(self.path).headers["cache-control"], "no-store")

    def test_missing_password_fails_closed(self):
        other = self.enterContext(TestClient(create_app(self.directory / "unconfigured.sqlite3", lambda _: b"a",
            admin_password="")))
        self.assertEqual(other.get("/").status_code, 503)
        self.assertEqual(other.get("/healthz").status_code, 503)

    def test_track_upload_range_replace_and_delete(self):
        content = wav_bytes()
        response = self.admin.put(f"{self.path}/track", files={"file": ("sample.wav", content, "audio/wav")})
        self.assertEqual(response.status_code, 200, response.text)
        first = response.json()
        self.assertEqual(first["size_bytes"], len(content))
        self.assertTrue((self.audio / first["stored_name"]).is_file())
        audio = self.admin.get(f"{self.path}/track/audio")
        self.assertEqual(audio.content, content)
        self.assertEqual(audio.headers["content-type"], "audio/wav")
        part = self.admin.get(f"{self.path}/track/audio", headers={"Range": "bytes=0-15"})
        self.assertEqual(part.status_code, 206)
        self.assertEqual(part.content, content[:16])
        replaced = self.admin.put(f"{self.path}/track", files={"file": ("replacement.wav", content)}).json()
        self.assertNotEqual(first["stored_name"], replaced["stored_name"])
        self.assertFalse((self.audio / first["stored_name"]).exists())
        self.assertEqual(self.admin.delete(f"{self.path}/track").status_code, 204)
        self.assertFalse((self.audio / replaced["stored_name"]).exists())
        self.assertEqual(self.admin.get(f"{self.path}/track/audio").status_code, 404)

    def test_invalid_upload_does_not_replace_current_track(self):
        valid = self.admin.put(f"{self.path}/track", files={"file": ("sample.wav", wav_bytes())}).json()
        for filename, contents in [("bad.wav", b"not a wav"), ("bad.html", b"<script>")]:
            result = self.admin.put(f"{self.path}/track", files={"file": (filename, contents)})
            self.assertEqual(result.status_code, 422)
        with patch("music_service.audio.MAX_AUDIO_BYTES", 16):
            result = self.admin.put(f"{self.path}/track", files={"file": ("large.wav", wav_bytes())})
            self.assertEqual(result.status_code, 413)
        self.assertEqual(self.admin.get(f"{self.path}/track").json(), valid)
        self.assertEqual(list(self.audio.iterdir()), [self.audio / valid["stored_name"]])

    def test_publish_snapshot_only_and_unpublish(self):
        self.assertEqual(self.public.get(self.page).status_code, 404)
        self.assertNotIn("Original exercise", self.public.get("/music/").text)
        self.assertEqual(self.admin.put(f"{self.path}/publication", json={"rights_confirmed": False}).status_code, 422)
        self.assertEqual(self.admin.put(f"{self.path}/publication", json={"rights_confirmed": True}).status_code, 200)
        page = self.public.get(self.page)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Original exercise", page.text)
        self.assertIn("E|--3--|", page.text)
        self.assertNotIn("[00:00.000]", page.text)
        self.assertIn("&lt;script&gt;", page.text)
        self.assertNotIn("<script>alert(1)</script>", page.text)
        self.admin.put(self.path, json={"title": "Private unsaved edit", "bass_tab": "private text"})
        self.assertNotIn("private text", self.public.get(self.page).text)
        self.assertEqual(self.admin.delete(f"{self.path}/publication").status_code, 204)
        self.assertEqual(self.public.get(self.page).status_code, 404)

    def test_public_process_has_no_private_routes_or_files(self):
        self.admin.put(f"{self.path}/track", files={"file": ("secret.wav", wav_bytes())})
        self.admin.post(f"{self.path}/recordings", json={"seconds": 2})
        self.admin.put(f"{self.path}/publication", json={"rights_confirmed": True})
        for path in ["/", "/docs", "/openapi.json", self.path, f"{self.path}/track/audio",
                     "/api/recordings/1/audio", "/music/tabs.json"]:
            self.assertEqual(self.public.get(path).status_code, 404, path)
        self.assertEqual(self.public.post(self.page, json={}).status_code, 405)
        data = json.loads((self.snapshot / "tabs.json").read_text())
        self.assertEqual(set(data[0]), {"id", "title", "artist", "bass_tab"})
        self.assertNotIn("secret.wav", json.dumps(data))

    def test_delete_song_cascades_and_cleans_snapshot(self):
        track = self.admin.put(f"{self.path}/track", files={"file": ("sample.wav", wav_bytes())}).json()
        self.admin.put(f"{self.path}/publication", json={"rights_confirmed": True})
        self.assertEqual(self.admin.delete(self.path).status_code, 204)
        self.assertFalse((self.audio / track["stored_name"]).exists())
        self.assertEqual(self.public.get(self.page).status_code, 404)

    def test_old_database_migration(self):
        legacy = self.directory / "legacy.sqlite3"
        with sqlite3.connect(legacy) as db:
            db.executescript("""
              CREATE TABLE songs (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, artist TEXT NOT NULL, bass_tab TEXT NOT NULL);
              INSERT INTO songs (id,title,artist,bass_tab) VALUES (7,'Old song','Old artist','E|--2--|');
            """)
        migrated = self.enterContext(TestClient(create_app(legacy, lambda _: b"clip")))
        self.assertEqual(migrated.get("/api/songs/7").json()["title"], "Old song")
        self.assertEqual(migrated.put("/api/songs/7/track", files={"file": ("sample.wav", wav_bytes())}).status_code, 200)

    def test_browser_workflow_upload_publish_and_remove(self):
        song_page = f"/songs/{self.song['id']}"
        result = self.admin.post(f"{song_page}/track", files={"file": ("sample.wav", wav_bytes())})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertIn("song-player", result.text)
        result = self.admin.post(f"{song_page}/publish", data={"rights_confirmed": "true"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(self.public.get(self.page).status_code, 200)
        result = self.admin.post(f"{song_page}/unpublish")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.public.get(self.page).status_code, 404)
