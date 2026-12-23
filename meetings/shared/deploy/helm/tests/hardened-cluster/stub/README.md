# stub

Stand-ins for what such a cluster runs beside Vexa. One server, one file per system.

- `admission.py` — The admission control: refuses a pod that asks for more than a restricted cluster allows, and sets what OpenShift's `restricted-v2` sets
- `journey.py` — The person's side: send a bot and read the transcript
- `server.py` — Serves the one stand-in it is started for: `server.py stt|scc`
- `speech_to_text.py` — The speech-to-text service

`../run.sh` hands these files to a stock `python:3.12-slim` through a ConfigMap; only the standard library is used.
`journey.py <step>` prints `RESULT <step> PASS|FAIL …` and exits 0 only on PASS.
