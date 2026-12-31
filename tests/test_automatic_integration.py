"""End-to-end regression for sources that permit only one listener."""

import shutil
import subprocess
import tempfile
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread

from pydantic import HttpUrl

from music_service.automatic import AutomaticRecorder
from music_service.sessions import Sessions


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class AutomaticRecorderIntegrationTests(unittest.TestCase):
    def test_single_listener_records_two_plays_and_finalizes_flac(self):
        # Opposite polarity channels must not cancel in the level detector.
        signal = r"if(between(t\,1\,4)+between(t\,6\,9)\,0.2*sin(2*PI*440*t)\,0)"
        source = subprocess.check_output([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
            f"aevalsrc={signal}|-({signal}):s=44100", "-t", "11",
            "-b:a", "128k", "-f", "mp3", "pipe:1",
        ])
        listener = Lock()
        rejected = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                if not listener.acquire(blocking=False):
                    rejected.append(True)
                    self.send_error(503, "Only one listener permitted")
                    return
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/mpeg")
                    self.end_headers()
                    for offset in range(0, len(source), 3200):
                        self.wfile.write(source[offset:offset + 3200])
                        self.wfile.flush()
                        time.sleep(0.02)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    listener.release()

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, tempfile.TemporaryDirectory() as root:
            server_thread = Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            sessions = Sessions(Path(root), HttpUrl(f"http://127.0.0.1:{server.server_port}/live.mp3"))
            recorder = AutomaticRecorder(sessions, start_seconds=1, stop_seconds=1)
            recorder.start()
            try:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    recorded = sessions.list()
                    if len(recorded) >= 2 and not any(item["active"] for item in recorded):
                        break
                    time.sleep(0.05)
            finally:
                recorder.close()
                sessions.close()
                server.shutdown()
                server_thread.join(timeout=3)
            self.assertEqual(rejected, [])
            self.assertEqual(len(recorded), 2)
            self.assertTrue(all(item["has_audio"] for item in recorded))
            for path in Path(root).glob("*/master.flac"):
                subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(path),
                                "-f", "null", "-"], check=True, timeout=10)
                duration = float(subprocess.check_output([
                    "ffprobe", "-v", "error", "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1", str(path),
                ]))
                self.assertGreater(duration, 2.5)
