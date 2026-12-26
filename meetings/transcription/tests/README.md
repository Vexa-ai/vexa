# tests

The service on a stand-in for the model: no GPU, no download, no network. `conftest.py` makes it
(`make_service`). How well the real model hears is not tested here.

| File | What it holds to |
|---|---|
| `test_settings.py` | what stops the start |
| `test_health.py` | `/health` before and after the model is loaded; `/` |
| `test_api.py` | the token, the form, and word times asked for in either spelling |
| `test_contract.py` | the [`transcription.v1`](../../shared/contracts/transcription.v1) goldens: requests accepted, answers and errors given |
| `test_admission.py` | which request gets a slot, which waits and which is refused |
| `test_attempts.py` | which attempt becomes the answer; files that cannot be read; the API pages in production |
| `test_formats.py` | which files are read, with the real ffmpeg, and its environment |
| `test_load_management.py` | the number of requests at once by device, and the time limit that frees a slot |
| `test_decode_off_the_loop.py` | the file is read and the model works on threads of their own, so `/health` answers meanwhile |
| `test_hotwords_warmup.py` | hot words reach the model; how the model is loaded and warmed up |
