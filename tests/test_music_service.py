from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from fastapi.testclient import TestClient

from music_service.library import MusicLibrary
from music_service.main import create_app
from music_service.models import SongInput
from music_service.recorder import CaptureFailed


class MusicServiceTests(TestCase):
    def setUp(self) -> None:
        self.database = Path(self.enterContext(TemporaryDirectory())) / "music.sqlite3"
        self.capture = Mock(return_value=b"audio-response-fixture")
        self.client = self.enterContext(TestClient(create_app(self.database, self.capture)))

    def test_browser_forms_save_and_display_tab(self) -> None:
        created = self.client.post("/songs", data={"title": "  Test song  "}, follow_redirects=False)
        self.assertEqual(created.status_code, 303)
        song_page = created.headers["location"]

        tab = "\nG|----|\nD|--2-|\nA|----|\nE|----|\n<script>alert(1)</script>"
        saved = self.client.post(song_page, data={"title": "Test song", "bass_tab": tab})
        self.assertEqual(saved.status_code, 200)
        self.assertIn(escape(tab), saved.text)
        self.assertNotIn("<script>alert(1)</script>", saved.text)
        self.assertEqual(self.client.get(f"/api{song_page}").json()["bass_tab"], tab)

    def test_api_song_crud_and_capture_playback(self) -> None:
        song = self.client.post("/api/songs", json={"title": "Vinyl test"})
        self.assertEqual(song.status_code, 201)
        song_url = f"/api/songs/{song.json()['id']}"
        self.assertEqual(self.client.get("/api/songs").json(), [song.json()])
        updated = self.client.put(song_url, json={"title": "New title", "bass_tab": "E|--3--|"})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(self.client.get(song_url).json(), updated.json())

        clips_url = f"{song_url}/recordings"
        self.assertEqual(self.client.post(clips_url, json={"seconds": 31}).status_code, 422)
        self.capture.assert_not_called()

        recording = self.client.post(clips_url, json={"seconds": 2})
        self.assertEqual(recording.status_code, 201)
        self.assertEqual(self.client.get(clips_url).json(), [recording.json()])
        self.capture.assert_called_once_with(2)
        audio_url = f"/api/recordings/{recording.json()['id']}/audio"
        audio = self.client.get(audio_url)
        self.assertEqual(audio.headers["content-type"], "audio/mpeg")
        self.assertEqual(audio.content, self.capture.return_value)

        restarted = self.enterContext(TestClient(create_app(self.database, self.capture)))
        self.assertEqual(restarted.get(audio_url).content, audio.content)
        self.assertEqual(restarted.delete(song_url).status_code, 204)
        self.assertEqual(restarted.get(song_url).status_code, 404)
        self.assertEqual(restarted.get(audio_url).status_code, 404)

    def test_failed_capture_does_not_save_a_clip(self) -> None:
        song = self.client.post("/api/songs", json={"title": "Vinyl test"}).json()
        clips_url = f"/api/songs/{song['id']}/recordings"
        self.capture.side_effect = CaptureFailed("Audio source unavailable")

        self.assertEqual(self.client.post(clips_url, json={"seconds": 2}).status_code, 502)
        self.assertEqual(self.client.get(clips_url).json(), [])

    def test_capture_cannot_attach_to_a_replacement_song(self) -> None:
        library = MusicLibrary(self.database)
        song = library.add_song(SongInput(title="Original"))

        def replace_song_during_capture(_: int) -> bytes:
            library.delete_song(song.id)
            library.add_song(SongInput(title="Replacement"))
            return b"audio-response-fixture"

        self.capture.side_effect = replace_song_during_capture
        response = self.client.post(f"/api/songs/{song.id}/recordings", json={"seconds": 2})
        self.assertEqual(response.status_code, 404)
        replacement, = self.client.get("/api/songs").json()
        self.assertNotEqual(replacement["id"], song.id)
        self.assertEqual(self.client.get(f"/api/songs/{replacement['id']}/recordings").json(), [])
