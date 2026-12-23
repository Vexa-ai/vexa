"""The service on a stand-in for faster-whisper: no GPU, no model download, no network.

`TestClient(app)` without the `with` block does not run the app's start, so the model stays unloaded
unless a test puts one in.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_transcription.app import create_app
from vexa_transcription.model import WhisperTranscriber
from vexa_transcription.settings import DecodingSettings, LoadSettings, ModelSettings, Settings, read_settings
from vexa_transcription.slots import Slots

TOKEN = "example-token"


@dataclass
class Service:
    app: FastAPI
    client: TestClient      # sends the token
    stranger: TestClient    # sends none
    transcriber: WhisperTranscriber
    slots: Slots
    settings: Settings


def make_service(model: Any = None, *, token: str = TOKEN, decoding: DecodingSettings = DecodingSettings(),
                 **load: Any) -> Service:
    """The app as it is served, with `model` as the loaded faster-whisper model (None: not loaded yet)."""
    settings = Settings(api_token=token, model=ModelSettings(device="cuda"), decoding=decoding,
                        load=LoadSettings(**{"max_active": 20, **load}))
    transcriber = WhisperTranscriber(settings.model, slots=settings.load.max_active)
    transcriber._model = model
    slots = Slots(settings.load)
    app = create_app(settings, transcriber, slots=slots)
    return Service(app, TestClient(app, headers={"X-API-Key": token}), TestClient(app), transcriber, slots, settings)


def settings_of(**env: str) -> Settings:
    """The settings of an environment that holds these and a token."""
    return read_settings({"API_TOKEN": TOKEN, **env})


@pytest.fixture
def client() -> TestClient:
    return make_service().client


@pytest.fixture
def loaded() -> TestClient:
    """The model is loaded: a stand-in that is never asked."""
    return make_service(object()).client
