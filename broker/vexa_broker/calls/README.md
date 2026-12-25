# calls: the calls themselves.

Every way a key is used lies in one folder, so one can read all of them.

| File | What it holds |
|---|---|
| `request.py` | `POST /request`: the whole path of a call, and one request is one call |
| `declared_call.py` | the call made: its places filled, sent, its answer cut |
| `mail_form.py` | a mail message, read from an answer or put together as a draft; a draft is made once |
| `service.py` | with a service's own key, for the automations the list names |
| `public.py` | without a key; only the status comes back |
| `file.py` | an answer that is a file, passed on as it comes |
| `lines.py` | an answer that stays open |
| `feed.py` | one line to the service, any number of readers |
| `recap.py` | `POST /recap`: a call's words made into a recap with the operator's own key; off by default |
| `model.py` | a paid call of a model: agreed to, reserved, settled |
