# vexa_transcription

The transcription service: one HTTP route in the shape of OpenAI's, over a Whisper model.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: `create_app` |
| `__main__.py` | `python -m vexa_transcription`: reads the settings and serves the app on the real model |
| `app.py` | the routes, and the steps of one request in order |
| `audio.py` | an uploaded file as the samples the model takes |
| `authorisation.py` | who may send audio |
| `best_attempt.py` | one request's text: which attempt is believed, and what is returned when none is |
| `config.v1.json` | the settings this service reads, each with its default |
| `model.py` | the model behind one port, each call on a thread of its own |
| `settings.py` | every setting, read once at the start |
| `slots.py` | how many requests run at once, and what happens to the next one |
| `version.py` | the version the service says it is |
