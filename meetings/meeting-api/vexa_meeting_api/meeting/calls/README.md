# calls

A call is a meeting on the deployment's own LiveKit server (`platform: "vexa_call"`). This folder
makes the call's room with its transcription notice, hands `bots.spawn` the listener's invocation
block, lets people in, and closes the room when the meeting ends. `POST /bots` starts a call; the routes of
`router.py` are for its people. The LiveKit key stays in this service: a browser gets a token for one room.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `start.py` | `prepare_call`: the room, its notice and the listener's `invocation.v1` `call` block; `record_meeting` |
| `invite.py` | the link's secret: made from the room and its link number, never stored |
| `seat.py` | the proof that somebody is a given participant, for their own choice and for coming back |
| `join.py` | the steps: link, look, join, choose, remove, end for everyone |
| `customer_server.py` | a person's own LiveKit server: saved in the credential broker, its address checked, one of its rooms listened to |
| `router.py` | those steps as routes; which need a signed-in person and which a guest may call |
| `end.py` | the meeting ended, or never started: mark the room ended, delete it when no person is in it |
| `notice.py` | the room's metadata, the one place its fields are written |
| `one_writer.py` | the lock on a room's notice, so that the start, a renewed link and the end never undo each other |
| `limits.py` | `CallLimits`: how long, how many, and whether transcription can be switched off (`CALL_*`) |
| `deployment.py` | `Calls`: this deployment's LiveKit server and its rooms, or None |
| `livekit_tokens.py` | `LiveKitConfig` and the three access tokens: participant, listener, room service |
| `ports.py` | `CallRooms`, what the folder asks of a room service; `LiveKitServers`, where people's own servers are kept |
| `http_livekit.py` | `RoomService`: `CallRooms` over LiveKit's Twirp room service |
| `fakes.py` | `InMemoryCallRooms`: the stand-in, so the folder runs with no LiveKit |
| `errors.py` | why a call could not start, or a step was refused |

Environment: `LIVEKIT_URL`, `LIVEKIT_INTERNAL_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`,
`CALL_MAX_DURATION_SEC`, `CALL_EMPTY_GRACE_SEC`, `CALL_FIRST_JOIN_TIMEOUT_SEC`,
`CALL_MAX_PARTICIPANTS`, `CALL_TRANSCRIPTION_SWITCHABLE`, `CALL_TRANSCRIBE_SHARED_SCREEN`,
`CALL_OWN_SERVERS`. `LIVEKIT_API_SECRET` also keys each call's link secret, its seats and the owner's identity in the
room: a new secret ends every link and seat of the calls going on, and their owners can no longer manage them, so change
it between calls.
Without `LIVEKIT_URL` a `vexa_call` request answers `503 calls_not_deployed`, unless it names a room on the
person's own server (`livekit_room`), which needs `CALL_OWN_SERVERS` and the credential broker instead.
