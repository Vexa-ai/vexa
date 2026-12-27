# infra

Plain machinery with no meeting in it: the database pool, the logger, the metrics, how a flag is read,
and how one replica is chosen to run a tick. Only `stt_client.py` imports another folder of the service:
what it logs is masked in `doors/outbound`.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `db.py` | the one way to open the Postgres pool, so every engine keeps the same per-pod ceiling |
| `logs.py` | the one logger (logevent.v1), the trace id every line of a request shares, and what a line may say of a failed write |
| `storable.py` | what text a database row can hold: the one place that knows |
| `metrics.py` | the metric families of bot launches, hot bot rollouts and the read log, and the calls that count |
| `env_flags.py` | a boolean flag read so that an empty value never inverts its default |
| `removed_config.py` | retired keys, named at boot while one is still set |
| `single_flight.py` | one runner per interval across replicas, the `AdvisoryLock` port, and its two locks on Postgres: of the connection for a loop, of a transaction for a few seconds |
| `config.v1.json` | the declaration of every setting this service reads |
| `declared_settings.py` | the shared check of that declaration at boot, the state of each optional part, and how one setting is read |
| `features.py` | which optional features this deployment has switched on |
| `media_tools.py` | the environment ffmpeg and ffprobe run in |
| `stt_client.py` | one request to a transcription service, for a recording |

## Tests

`tests/` proves the settings check, the flag reading, the metrics' names and labels, the environment of the
media tools, and that one replica runs a tick.
