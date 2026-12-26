"""What one audio frame from the browser must look like to be taken: a capture.v1 frame with no
name, an Int32 track, a Float64 capture time in epoch milliseconds, then mono 16 kHz Float32 PCM."""
from __future__ import annotations

import math
import struct
from typing import Optional

SAMPLE_RATE = 16_000
HEADER_BYTES = 12
NAME_FLAG = 0x80000000
#: One frame carries at most a second of audio (a browser sends ~100–250 ms).
MAX_FRAME_SAMPLES = SAMPLE_RATE
#: A plausible capture time, epoch ms: 2001-09-09 to 2100-01-01.
EPOCH_MS_MIN = 1e12
EPOCH_MS_MAX = 4.1e12


def frame_samples(frame: bytes) -> Optional[int]:
    """The sample count of a no-name capture.v1 audio frame, or None when it is not one."""
    n = len(frame)
    if n < HEADER_BYTES or (n - HEADER_BYTES) % 4:
        return None
    track, ts = struct.unpack_from("<id", frame, 0)
    # The capture time is epoch milliseconds (capture.v1: the sender stamps it, nobody restamps).
    if track < 0 or track & NAME_FLAG or not math.isfinite(ts) or not EPOCH_MS_MIN <= ts <= EPOCH_MS_MAX:
        return None
    samples = (n - HEADER_BYTES) // 4
    if samples == 0 or samples > MAX_FRAME_SAMPLES:
        return None
    return samples
