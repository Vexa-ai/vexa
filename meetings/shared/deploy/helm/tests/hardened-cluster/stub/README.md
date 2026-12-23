# stub

Stand-ins for what such a cluster runs beside Vexa. One server, one file per system.

- `admission.py` — The admission control: refuses a pod that asks for more than a restricted cluster allows, and sets what OpenShift's `restricted-v2` sets
- `identity_provider.py` — The operator's own OpenID Connect provider; its ID tokens carry no `email_verified`
- `journey.py` — The person's side: sign in, make a workspace, chat, send a bot and read the transcript
- `language_model.py` — The language model: OpenAI-compatible, with tool calls and streaming
- `load_balancer.py` — The TLS front
- `server.py` — Serves the one stand-in it is started for: `server.py model|stt|idp|scc|lb`
- `speech_to_text.py` — The speech-to-text service

`../run.sh` hands these files to a stock `python:3.12-slim` through a ConfigMap; only the standard library is used.
`journey.py <step>` prints `RESULT <step> PASS|FAIL …` and exits 0 only on PASS.
