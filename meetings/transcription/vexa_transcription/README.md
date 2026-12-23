# vexa_transcription

The transcription service: one HTTP route in the shape of OpenAI's, over a Whisper model.

| File | Why it exists |
|---|---|
| `__init__.py` | makes the folder a package |
| `__main__.py` | `python -m vexa_transcription`: serves the app |
| `app.py` | the settings, the model, the slots for requests at once, and the routes |
| `version.py` | the version the service says it is |
