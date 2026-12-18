import logging
import subprocess

from pydantic import HttpUrl

logger = logging.getLogger(__name__)


class CaptureFailed(RuntimeError):
    """FFmpeg could not produce an audio clip."""


class RecorderUnavailable(CaptureFailed):
    """FFmpeg could not be started."""


class CaptureTimedOut(CaptureFailed):
    """The recording exceeded its deadline."""


def capture_icecast(url: HttpUrl, seconds: int) -> bytes:
    command = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel", "error",
        "-xerror",
        "-abort_on", "empty_output",
        "-rw_timeout", "5000000",
        "-protocol_whitelist", "http,https,tcp,tls",
        "-i", str(url),
        "-map", "0:a:0",
        "-map_metadata", "-1",
        "-t", str(seconds),
        "-ac", "2",
        "-c:a", "libmp3lame",
        "-b:a", "128k",
        "-f", "mp3",
        "pipe:1",
    ]
    try:
        result = subprocess.run(command, capture_output=True, check=True, timeout=seconds + 10)
    except OSError as error:
        raise RecorderUnavailable("FFmpeg could not be started. Check that it is installed.") from error
    except subprocess.TimeoutExpired as error:
        raise CaptureTimedOut("The recording timed out.") from error
    except subprocess.CalledProcessError as error:
        logger.warning("FFmpeg capture failed with exit code %s", error.returncode)
        raise CaptureFailed("Could not record audio from the configured Icecast stream.") from error
    return result.stdout
