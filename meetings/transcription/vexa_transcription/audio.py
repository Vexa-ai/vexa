"""An uploaded file as the samples the model takes."""
from __future__ import annotations

import io
import logging
import os
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi import HTTPException

logger = logging.getLogger(__name__)

FFMPEG_LIMIT_S = 120
#: The rate the model takes.
RATE = 16000
#: The containers ffmpeg reads, by its own names: `mov` is MP4 and M4A, `matroska` is WebM.
FORMATS = "wav,mp3,flac,ogg,mov,matroska,aac,caf,aiff,asf,amr"
#: What ffmpeg gets of the service's environment.
_ENVIRONMENT = ("PATH", "HOME", "TMPDIR", "LANG")


def decode(body: bytes) -> np.ndarray:
    """One channel of 32-bit float samples at `RATE`. Read directly when the format allows (WAV, MP3, FLAC,
    OGG) and the file is at `RATE`, else through ffmpeg (another rate, WebM, M4A and the rest of `FORMATS`);
    400 when neither can read it."""
    try:
        samples, rate = sf.read(io.BytesIO(body), dtype=np.float32)
    except Exception as unread:
        logger.warning(f"soundfile failed ({unread}), trying ffmpeg fallback")
        samples, rate = _through_ffmpeg(body, unread)
    if rate != RATE:
        samples, rate = _through_ffmpeg(body, ValueError(f"the file is at {rate} Hz, not {RATE} Hz"))
    logger.info(f"Decoded audio - shape: {samples.shape}, sample_rate: {rate}")
    if len(samples.shape) > 1:
        samples = np.mean(samples, axis=1)
    return np.ascontiguousarray(samples, dtype=np.float32)


def _through_ffmpeg(body: bytes, unread: Exception):
    """The temporary files are removed whether or not it worked."""
    with tempfile.TemporaryDirectory() as folder:
        source, target = Path(folder, "in.webm"), Path(folder, "out.wav")
        try:
            source.write_bytes(body)
            done = subprocess.run(
                ["ffmpeg", "-hide_banner", "-v", "error", "-y", "-protocol_whitelist", "file", "-format_whitelist", FORMATS, "-i", str(source),
                 "-ar", str(RATE), "-ac", "1", "-f", "wav", str(target)],
                capture_output=True, timeout=FFMPEG_LIMIT_S,
                env={name: os.environ[name] for name in _ENVIRONMENT if name in os.environ},
            )
            if done.returncode != 0:
                raise RuntimeError(f"ffmpeg failed: {done.stderr.decode()[:500]}")
            return sf.read(str(target), dtype=np.float32)
        except FileNotFoundError:
            logger.error("ffmpeg not installed - cannot decode non-WAV formats")
            raise HTTPException(status_code=400, detail=f"Failed to decode audio file: {unread}. "
                                                        "Install ffmpeg for webm/opus support.")
        except Exception as failed:
            logger.error(f"ffmpeg fallback also failed: {failed}")
            raise HTTPException(status_code=400, detail=f"Failed to decode audio file: {failed}")
