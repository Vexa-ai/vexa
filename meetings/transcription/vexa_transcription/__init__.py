"""Speech to text over HTTP: one audio file in, timed text out (transcription.v1)."""
from vexa_transcription.app import create_app

__all__ = ["create_app"]
