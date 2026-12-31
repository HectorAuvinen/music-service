"""Signal-driven recording controller for the private application."""
import logging
import math
import os
import select
import subprocess
from array import array
from collections import deque
from datetime import datetime, timezone
from threading import Event, Thread
from time import monotonic

from .sessions import SessionInput

logger = logging.getLogger(__name__)
RATE = 44100
WINDOW = RATE // 4
WINDOW_BYTES = WINDOW * 2 * 4
PCM_TIMEOUT = 15
RETRY_DELAY = 3


class SignalDetector:
    def __init__(self, threshold=-45, start_seconds=2, stop_seconds=20):
        if not -100 <= threshold < 0 or min(start_seconds, stop_seconds) <= 0:
            raise ValueError("Invalid automatic recording settings")
        self.threshold = threshold
        self.start_seconds = start_seconds
        self.stop_seconds = stop_seconds
        self.loud = self.quiet = 0

    def observe(self, level, active):
        if level >= self.threshold:
            self.loud += 0.25
            self.quiet = 0
        else:
            self.quiet += 0.25
            self.loud = 0
        if not active and self.loud >= self.start_seconds:
            self.loud = 0
            return "start"
        if active and self.quiet >= self.stop_seconds:
            self.quiet = 0
            return "stop"
        return None


def level_db(pcm):
    samples = array("i", pcm)
    if not samples:
        return -math.inf
    power = sum(value * value for value in samples) / len(samples)
    return 10 * math.log10(power / (2**31)**2) if power else -math.inf


def read_window(stream, shutdown, timeout=PCM_TIMEOUT):
    """Read one PCM window, even if FFmpeg stalls without exiting."""
    deadline = monotonic() + timeout
    pcm = bytearray()
    while len(pcm) < WINDOW_BYTES:
        if shutdown.is_set():
            return b""
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("Automatic recording monitor produced no complete PCM window")
        readable, _, _ = select.select([stream], [], [], min(remaining, 0.25))
        if not readable:
            continue
        chunk = os.read(stream.fileno(), WINDOW_BYTES - len(pcm))
        if not chunk:
            break
        pcm.extend(chunk)
    return bytes(pcm)


class AutomaticRecorder:
    def __init__(self, sessions, threshold=-45, start_seconds=2, stop_seconds=20):
        self.sessions = sessions
        self.settings = threshold, start_seconds, stop_seconds
        SignalDetector(*self.settings)
        self.shutdown = Event()
        self.thread = Thread(target=self.run, name="automatic-recording", daemon=True)
        self.owned = None

    def start(self):
        self.thread.start()

    def close(self):
        self.shutdown.set()
        self.thread.join(timeout=15)

    def stop_owned(self):
        with self.sessions.lock:
            active = self.sessions.active
            if active and active[0] == self.owned:
                self.sessions.stop()
            self.owned = None

    def run(self):
        while not self.shutdown.is_set():
            process = None
            try:
                detector = SignalDetector(*self.settings)
                pre_roll = deque(maxlen=math.ceil(detector.start_seconds / 0.25))
                process = subprocess.Popen([
                    "ffmpeg", "-nostdin", "-v", "error", "-rw_timeout", "5000000",
                    "-i", str(self.sessions.source), "-map", "0:a:0",
                    "-ac", "2", "-ar", str(RATE), "-f", "s32le", "pipe:1",
                ], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
                while not self.shutdown.is_set():
                    pcm = read_window(process.stdout, self.shutdown)
                    if len(pcm) != WINDOW_BYTES:
                        if not self.shutdown.is_set():
                            logger.warning("Automatic recording monitor disconnected; reconnecting")
                        break
                    with self.sessions.lock:
                        active = self.sessions.active
                        if active and active[1].poll() is not None:
                            result = self.sessions.stop()
                            if active[0] == self.owned and result["exit_code"] != 0:
                                logger.warning("Automatic recording encoder exited: %s", result)
                            active = None
                        if not active or active[0] != self.owned:
                            self.owned = None

                        if active is None:
                            pre_roll.append(pcm)
                        else:
                            pre_roll.clear()
                        action = detector.observe(level_db(pcm), self.owned is not None)
                        if action == "start" and active is None:
                            title = datetime.now(timezone.utc).isoformat(timespec="seconds")
                            self.sessions.start_pcm(SessionInput(title=f"Automatic {title}"), RATE)
                            self.owned = self.sessions.active[0]
                            for window in pre_roll:
                                self.sessions.write_pcm(window)
                            pre_roll.clear()
                            logger.info("Automatic recording started: %s", self.owned)
                        elif action == "stop":
                            self.stop_owned()
                            logger.info("Automatic recording stopped")
                        elif self.owned is not None:
                            self.sessions.write_pcm(pcm)
            except Exception:
                # A failure in capture, decoding or session handling must not
                # permanently terminate the background worker.
                logger.exception("Automatic recording monitor failed; reconnecting")
            finally:
                try:
                    if process is not None:
                        try:
                            if process.poll() is None:
                                process.kill()
                            process.wait(timeout=5)
                        finally:
                            process.stdout.close()
                except Exception:
                    logger.exception("Automatic recording monitor cleanup failed")
                try:
                    self.stop_owned()
                except Exception:
                    self.owned = None
                    logger.exception("Automatic recording session cleanup failed")
            self.shutdown.wait(RETRY_DELAY)
