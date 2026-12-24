import math
import unittest
from array import array

from music_service.automatic import SignalDetector, level_db


class AutomaticRecordingTests(unittest.TestCase):
    def test_silence_and_signal(self):
        self.assertEqual(level_db(bytes(4000)), -math.inf)
        self.assertAlmostEqual(level_db(array("h", [16384] * 2000).tobytes()), -6.0206, places=3)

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
