import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from music_service.main import create_app


class SessionMetadataTests(unittest.TestCase):
    def test_existing_recording_can_be_edited_and_downloaded(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root) / "sessions" / str(uuid4())
            directory.mkdir(parents=True)
            session_id = directory.name
            metadata = {"id": session_id, "title": "Automatic session", "artist": "",
                        "source": "http://bean:8000/live.mp3"}
            (directory / "metadata.json").write_text(json.dumps(metadata))
            (directory / "master.flac").write_bytes(b"fLaC-test")
            app = create_app(Path(root) / "music.sqlite3", lambda _: b"",
                             admin_password="test-password")
            auth = ("admin", "test-password")
            with TestClient(app) as client:
                endpoint = f"/api/audio/sessions/{session_id}"
                self.assertEqual(client.get(endpoint).status_code, 401)
                before = client.get(endpoint, auth=auth).json()
                self.assertEqual(before["album"], "")
                self.assertTrue(before["has_audio"])
                body = {"title": "Album – Side A", "artist": "Artist",
                        "album": "Album", "side": "A"}
                response = client.put(endpoint, json=body, auth=auth)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["album"], "Album")
                self.assertEqual(response.json()["source"], metadata["source"])
                self.assertEqual(response.json()["created_at"], before["created_at"])
                self.assertEqual(client.get("/recordings", auth=auth).status_code, 200)
                self.assertIn("Album", client.get("/recordings", auth=auth).text)
                body["side"] = "B"
                response = client.post(f"/recordings/{session_id}/metadata", data=body,
                                       auth=auth, follow_redirects=False)
                self.assertEqual(response.status_code, 303)
                self.assertEqual(client.get(endpoint, auth=auth).json()["side"], "B")
                self.assertEqual(client.get(endpoint + "/audio", auth=auth).content, b"fLaC-test")
                self.assertEqual(client.put(endpoint, json={"title": ""}, auth=auth).status_code, 422)
                self.assertEqual(client.get(f"/api/audio/sessions/{uuid4()}", auth=auth).status_code, 404)
            self.assertEqual(json.loads((directory / "metadata.json").read_text())["side"], "B")
