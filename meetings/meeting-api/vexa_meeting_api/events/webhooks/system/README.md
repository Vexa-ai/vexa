# webhooks/system

The operator's own targets: chosen in the deployment's configuration, frozen at boot, each with its
own secret, timeout and retry lists, so one slow or failing target never delays another.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `events.py` | which events a default target and a named target are told |
| `targets.py` | what a valid target is, and the Redis lists that are its alone |
| `envelope.py` | the allow-listed body a named target receives |
| `sink.py` | `SystemWebhookSink` for one target, `SystemWebhookFanout` for several |
| `from_env.py` | the environment keys, read once into sinks |
| `in_flight.py` | sends still on their way, awaited at shutdown |
| `pre_active.py` | a status before `active`, sent off the bot's path and logged |
| `drain.py` | one target's retry loop |
