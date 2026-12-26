"""Voices told apart in one microphone's sound: pieces of time, each with a voice number.

The separator is NVIDIA Nemotron 3 Diarization (licence OpenMDW-1.1, see shared/docs/licenses/THIRD_PARTY_LICENSES.md),
run on the whole recording at once. What it computes about each voice stays inside one call of `pieces`: the
model's activations and its memory of voices are local tensors, freed when the call returns. Nothing of them is
written to a file, a log or an answer; the answer is only start, end and a number that means "the same voice
within this recording". There is no way to compare a voice with another recording.

Off unless `VOICES_MODEL_DIR` names the model's folder. torch and transformers are imported only then.
"""
from __future__ import annotations

import gc
import os
from dataclasses import dataclass
from typing import Callable, List, Mapping, Optional, Protocol

import numpy as np

RATE = 16000
#: The model's frames are 10 ms apart in its output.
FRAME_S = 0.01
#: A frame counts as a voice's above this share.
THRESHOLD = 0.5
#: Shorter pieces are dropped: under this, a voice cannot be told from noise.
SHORTEST_S = 0.2


@dataclass(frozen=True)
class Piece:
    start: float
    end: float
    voice: int

    def as_answer(self) -> dict:
        return {"start": round(self.start, 2), "end": round(self.end, 2), "voice": self.voice}


class Separator(Protocol):
    """Samples at RATE in, frame activity out: an array of frames x voice slots, values 0 to 1."""

    def activity(self, samples: np.ndarray) -> np.ndarray: ...


def pieces(separator: Separator, samples: np.ndarray) -> List[Piece]:
    """The pieces of `samples` in which each voice speaks, in order of start. Voice numbers count from 1 in the
    order the voices first speak, so the numbers carry nothing of the model's own slots."""
    frames = separator.activity(samples)
    expected = int(len(samples) / RATE / FRAME_S)
    if abs(frames.shape[0] - expected) > max(2, expected // 100):
        # Times are read as FRAME_S per frame; a model with another step would scale every time wrongly.
        del frames
        raise ValueError("the separator's frames do not cover the sound")
    active = frames > THRESHOLD
    del frames
    try:
        found: List[tuple] = []
        for slot in range(active.shape[1]):
            edges = np.flatnonzero(np.diff(np.r_[0, active[:, slot].astype(np.int8), 0]))
            for s, e in zip(edges[::2], edges[1::2]):
                if (e - s) * FRAME_S >= SHORTEST_S:
                    found.append((s * FRAME_S, e * FRAME_S, slot))
    finally:
        del active
    found.sort()
    number: dict = {}
    out = []
    for start, end, slot in found:
        number.setdefault(slot, len(number) + 1)
        out.append(Piece(start, end, number[slot]))
    return out


class NemotronSeparator:
    """The model, loaded once per process from a local folder, run on the processor or the card."""

    def __init__(self, model_dir: str, *, device: str = "cpu", threads: int = 4):
        import torch
        from transformers import AutoModelForAudioFrameClassification, AutoProcessor

        torch.set_num_threads(threads)
        self._torch = torch
        self._device = device
        self._processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True)
        self._model = AutoModelForAudioFrameClassification.from_pretrained(
            model_dir, local_files_only=True, dtype=torch.float32).eval().to(device)

    def activity(self, samples: np.ndarray) -> np.ndarray:
        torch = self._torch
        with torch.inference_mode():
            inputs = self._processor([samples], sampling_rate=RATE).to(self._device)
            out = self._model(**inputs)
            frames = out.logits.float().sigmoid().cpu().numpy()[0]
            del inputs, out
        gc.collect()
        # Only the frames that cover the sound: the model pads its input.
        return frames[: int(len(samples) / RATE / FRAME_S)].copy()


@dataclass(frozen=True)
class VoicesSettings:
    model_dir: Optional[str]
    device: str = "cpu"
    threads: int = 4
    longest_s: float = 1800.0   # the longest sound taken: one voice note


def read_voices_settings(env: Optional[Mapping[str, str]] = None) -> VoicesSettings:
    env = os.environ if env is None else env
    folder = (env.get("VOICES_MODEL_DIR") or "").strip() or None
    return VoicesSettings(folder, (env.get("VOICES_DEVICE") or "cpu").strip(),
                          int((env.get("VOICES_THREADS") or "4").strip()),
                          float((env.get("VOICES_LONGEST_S") or "1800").strip()))


def separator_from(settings: VoicesSettings) -> Optional[Callable[[], Separator]]:
    """A loader of the separator, or None when the service does not tell voices apart."""
    if not settings.model_dir:
        return None
    return lambda: NemotronSeparator(settings.model_dir, device=settings.device, threads=settings.threads)
