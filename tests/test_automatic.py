import math
import os
import unittest
from array import array
from threading import Event, RLock, Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

from music_service.automatic import AutomaticRecorder, SignalDetector, level_db, read_window, WINDOW_BYTES


class AutomaticRecordingTests(unittest.TestCase):
    def test_silence_and_signal(self):
        self.assertEqual(level_db(bytes(4000)), -math.inf)
        self.assertAlmostEqual(level_db(array("i", [2**30] * 2000).tobytes()), -6.0206, places=3)

    def test_start_and_stop_delays(self):
        detector = SignalDetector()
        for _ in range(7):
            self.assertIsNone(detector.observe(-20, False))
        self.assertEqual(detector.observe(-20, False), "start")
        for _ in range(79):
            self.assertIsNone(detector.observe(-80, True))
        self.assertEqual(detector.observe(-80, True), "stop")

    def test_short_gaps_reset_delay(self):
        detector = SignalDetector()
        for _ in range(79):
            detector.observe(-80, True)
        detector.observe(-20, True)
        self.assertIsNone(detector.observe(-80, True))

    def test_transient_does_not_start(self):
        detector = SignalDetector()
        detector.observe(-10, False)
        detector.observe(-80, False)
        for _ in range(7):
            self.assertIsNone(detector.observe(-10, False))


    def test_monitor_read_times_out_on_stalled_pipe(self):
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb") as stream:
            try:
                os.write(writer, b"partial")
                with self.assertRaises(TimeoutError):
                    read_window(stream, Event(), timeout=0.05)
            finally:
                os.close(writer)

    def test_monitor_read_returns_full_window(self):
        reader, writer = os.pipe()
        pcm = bytes(WINDOW_BYTES)
        def write():
            with os.fdopen(writer, "wb") as stream:
                stream.write(pcm)

        thread = Thread(target=write)
        thread.start()
        with os.fdopen(reader, "rb") as stream:
            self.assertEqual(read_window(stream, Event()), pcm)
        thread.join(timeout=2)
        self.assertFalse(thread.is_alive())

    def test_monitor_read_honors_shutdown(self):
        reader, writer = os.pipe()
        shutdown = Event()
        shutdown.set()
        with os.fdopen(reader, "rb") as stream:
            try:
                self.assertEqual(read_window(stream, shutdown), b"")
            finally:
                os.close(writer)

    def test_worker_reconnects_after_timeout_and_cleanup_failure(self):
        sessions = SimpleNamespace(lock=RLock(), active=None, source="http://example.test/live")
        recorder = AutomaticRecorder(sessions)
        first, second = Mock(), Mock()
        first.poll.return_value = None
        first.wait.side_effect = OSError("cleanup failed")
        second.poll.return_value = None

        def read_again(*args):
            if read.call_count == 1:
                raise TimeoutError("PCM stalled")
            recorder.shutdown.set()
            return b""

        with (
            patch("music_service.automatic.subprocess.Popen", side_effect=[first, second]) as popen,
            patch("music_service.automatic.read_window", side_effect=read_again) as read,
            patch.object(recorder.shutdown, "wait", return_value=False),
            self.assertLogs("music_service.automatic", level="ERROR"),
        ):
            recorder.run()
        self.assertEqual(popen.call_count, 2)
        first.kill.assert_called_once()
        first.stdout.close.assert_called_once()
        second.kill.assert_called_once()
        second.stdout.close.assert_called_once()
