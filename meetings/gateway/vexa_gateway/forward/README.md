# forward

Forward sends an admitted call to the service behind its row and hands the answer back.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `http.py` | the forwards over HTTP: buffered, streamed and event stream; a service that does not answer is named |
| `jitsi_relay.py` | the two sockets a declared Jitsi server opens, relayed to meeting-api, which proves the server |
| `multiplex.py` | `/ws`: one socket on which a client follows the meetings it subscribes to |
| `vnc_relay.py` | the live view of a bot-account sign-in session: a websocket relayed to meeting-api |
| `voice_relay.py` | a voice note's audio: one websocket from the person's client, relayed to meeting-api |
