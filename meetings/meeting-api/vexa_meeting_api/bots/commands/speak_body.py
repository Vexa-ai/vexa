"""What a speak request says: the size of its body, its text or its audio, and the act they become (acts.v1).

Everything here refuses with 413 or 422 before any meeting is looked up.
"""
from __future__ import annotations

import base64
import binascii
import io
import json
import re
import wave
from typing import Optional

from fastapi import HTTPException

#: About thirty seconds of speech — one utterance, not a monologue.
MAX_SPEAK_CHARS = 500
MAX_SPEAK_BODY_BYTES = 16384
#: A body that carries audio: as much as the gateway lets through (its body_limit.py), about sixteen
#: seconds of 24 kHz mono.
MAX_SPEAK_AUDIO_BODY_BYTES = 1024 * 1024
MAX_SPEAK_AUDIO_SEC = 60

#: A TTS preset id, passed through to the bot. `auto` (or none) means the bot's `TTS_VOICE`.
_VOICE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class SpeakRefused(HTTPException):
    """A refusal that is also an audit line (`bot_speak_refused` with `reason`)."""

    def __init__(self, status_code: int, reason: str, detail: str, headers: Optional[dict] = None) -> None:
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.reason = reason


def read_act(raw: bytes, request_id: str) -> tuple[dict, dict]:
    """The act to publish (`speak` for `text`, `speak_audio` for `audio_base64`), and its length as the answer
    and the audit line state it. `audio_base64` is a WAV, or mono s16le PCM with `format: "pcm"`."""
    if len(raw) > MAX_SPEAK_AUDIO_BODY_BYTES:
        raise SpeakRefused(413, "body_too_large",
                           f"the request body is larger than {MAX_SPEAK_AUDIO_BODY_BYTES} bytes")
    try:
        body = json.loads(raw or b"null")
    except (ValueError, RecursionError):   # RecursionError: nested too deep to read
        body = None
    if not isinstance(body, dict):
        raise SpeakRefused(422, "bad_body", "the body must be a JSON object: {\"text\": \"…\"}")
    provided = sum(body.get(k) not in (None, "") for k in ("text", "audio_base64", "audio_url"))
    if provided > 1:
        raise SpeakRefused(422, "bad_body", "send either 'text' or 'audio_base64', not both")
    if body.get("audio_url") is not None:
        raise SpeakRefused(422, "audio_input", "audio_url is not supported — send a WAV, or PCM, as audio_base64")
    if body.get("audio_base64") is not None:
        return _read_audio(body, request_id)
    if len(raw) > MAX_SPEAK_BODY_BYTES:
        raise SpeakRefused(413, "body_too_large",
                           f"the request body is larger than {MAX_SPEAK_BODY_BYTES} bytes — send only "
                           "the text to speak")
    text = body.get("text")
    if not isinstance(text, str) or not text.strip():
        raise SpeakRefused(422, "bad_text", "'text' must be a non-empty string — send the sentence to say")
    if len(text) > MAX_SPEAK_CHARS:
        raise SpeakRefused(422, "text_too_long",
                           f"'text' is longer than {MAX_SPEAK_CHARS} characters — split it into "
                           "shorter requests")
    voice = body.get("voice")
    if voice is not None and (not isinstance(voice, str) or not _VOICE.match(voice)):
        raise SpeakRefused(422, "bad_voice",
                           "'voice' must be a TTS preset id: letters, digits, '_', '.' or '-', at most "
                           "64 characters — or leave it out to use the server's default voice")
    return speak_payload(text, request_id, None if voice in (None, "auto") else voice), {"chars": len(text)}


def speak_payload(text: str, request_id: str, voice: Optional[str]) -> dict:
    """The `acts.v1` `Speak` body — exactly its declared fields; `voice` only when named."""
    act = {"action": "speak", "text": text, "id": request_id}
    if voice:
        act["voice"] = voice
    return act


def speak_audio_payload(audio_base64: str, request_id: str) -> dict:
    """The `acts.v1` `SpeakAudio` body."""
    return {"action": "speak_audio", "audioBase64": audio_base64, "id": request_id}


def _decode_audio(value: object) -> bytes:
    if not isinstance(value, str) or not value:
        raise SpeakRefused(422, "bad_audio", "audio_base64 must be a non-empty base64 string")
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as error:
        raise SpeakRefused(422, "bad_audio", "audio_base64 is not valid base64") from error


def _wav(frames: bytes, *, channels: int, width: int, rate: int) -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(frames)
    return output.getvalue()


def _read_wav(payload: bytes) -> tuple[bytes, int, int, int]:
    """The samples of an uncompressed WAV with their channels, sample width and rate."""
    try:
        with wave.open(io.BytesIO(payload), "rb") as wav:
            return (wav.readframes(wav.getnframes()), wav.getnchannels(), wav.getsampwidth(),
                    wav.getframerate())
    except (wave.Error, EOFError, ValueError, RuntimeError) as error:   # RuntimeError: a chunk larger than the file
        raise SpeakRefused(422, "bad_audio", "audio_base64 is not an uncompressed (PCM) WAV file") from error


def _read_audio(body: dict, request_id: str) -> tuple[dict, dict]:
    """The act that plays the caller's own WAV or mono s16le PCM, and its length in seconds. What the
    bot's player gets is a WAV written here from the samples, never the caller's file."""
    raw = _decode_audio(body.get("audio_base64"))
    audio_format = body.get("format", "wav")
    if audio_format == "pcm":
        frames, channels, width, rate = raw, 1, 2, body.get("sample_rate", 24000)
        if not isinstance(rate, int) or isinstance(rate, bool):
            raise SpeakRefused(422, "bad_audio", "sample_rate must be an integer")
    elif audio_format == "wav":
        frames, channels, width, rate = _read_wav(raw)
    else:
        raise SpeakRefused(422, "bad_audio", "'format' must be wav or pcm")
    if not 8000 <= rate <= 96000 or channels not in (1, 2):
        raise SpeakRefused(422, "bad_audio", "the audio must be mono or stereo, 8000 to 96000 samples a second")
    if not 1 <= width <= 4:
        raise SpeakRefused(422, "bad_audio", "the audio must have 8 to 32 bits a sample")
    if not frames or len(frames) % (channels * width):
        raise SpeakRefused(422, "bad_audio", "the audio is empty or ends in the middle of a sample")
    seconds = round(len(frames) / (channels * width * rate), 1)
    if seconds > MAX_SPEAK_AUDIO_SEC:
        raise SpeakRefused(422, "audio_too_long",
                           f"the audio is longer than {MAX_SPEAK_AUDIO_SEC} seconds — split it")
    wav = _wav(frames, channels=channels, width=width, rate=rate)
    return speak_audio_payload(base64.b64encode(wav).decode("ascii"), request_id), {"seconds": seconds}
