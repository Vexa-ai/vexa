# jitsi_bridge

A self-hosted Jitsi sends a meeting's sound itself: its videobridge opens a WebSocket here and sends each
participant's Opus packets. No bot is in the room and no browser opens. This folder is the door: who may send, which
meeting it reaches, and what is written to the stream the bot reads (`meetings/bot/src/sources/jitsi-bridge/`).

meeting-api takes the socket, not the bot: a bot has no public address, and the bridge may call before the bot has
started. The gateway relays both sockets (`meetings/gateway/vexa_gateway/forward/jitsi_relay.py`).

| File | Why it exists |
|---|---|
| `__init__.py` | the door of this folder |
| `servers.py` | the declared servers, and the proof of a server's secret |
| `rooms.py` | which room is waited for, by which run of a meeting; how a room's name is compared |
| `grants.py` | what a launch prepares: writes its room down, tells the bot its stream, takes both back at the end |
| `router.py` | the two sockets, as a table |
| `door.py` | one socket: prove, find the meeting, pass on, close when the meeting is over |
| `messages.py` | Jitsi's messages, checked, and the entries the bot reads |
| `start.py` | starts a meeting when its room begins, where the owner switched that on |
| `limits.py` | the largest message, the operator's limit on messages, how long the stream lives |
| `errors.py` | why a socket is closed: a code and a fixed word |
| `mod_vexa_transcription.lua` | what the Jitsi administrator installs: turns the stream on, sends the names |
| `tests/` | the door against a stand-in made from the published protocol |

## Who may send, and what it reaches

`VEXA_JITSI_SERVERS` declares each server: the user it belongs to, its host, the SHA-256 of its secret. The server
presents the secret in `Authorization: Bearer`. It reaches only a meeting of that user, on that host, started with
`"source": "jitsi_bridge"`. Everything else is closed: a server that is unknown or has the wrong secret (4401, never
said which), a room nobody asked for (4404), a message that cannot be read (4400) or is over 64 KB (4413), and more
messages a second than `VEXA_JITSI_BRIDGE_MAX_MESSAGES_PER_SEC` allows (4429; off by default).

The bridge tries again after a close, at the latest after 30 seconds, so a meeting asked for while the room is already
talking gets its sound within that time. What the bridge sends before it is refused is thrown away.

A room is known by the exact name Jitsi's page makes for the server, never by a decoded one: a guest who opens
`%62oard` on the server does not reach the meeting of `board`.

With `"starts_by_itself": true` a room gets a meeting when its bridge connects, once for each conference: a meeting
somebody stopped is not started again, and a host on the block list of the calendar's automatic joins starts nothing.
A start refused before its meeting was written (the owner's limits could not be read, no free bot, or the account's
starts could not be counted) is tried again when the bridge connects next; one that failed after, or was stopped
while it started, is not.
Without it, only a meeting that was asked for is heard. A room gives its sound to the newest meeting that waits for it.

## The protocol

Read from what Jitsi publishes: the handbook on
[transcription](https://jitsi.github.io/handbook/docs/devops-guide/transcription/), the
[protocol of opus-transcriber-proxy](https://github.com/jitsi/opus-transcriber-proxy/blob/main/docs/claude/protocol.md),
the [message definitions](https://github.com/jitsi/jicoco/tree/master/jicoco-mediajson) and the bridge's
[exporter](https://github.com/jitsi/jitsi-videobridge/tree/master/jvb/src/main/kotlin/org/jitsi/videobridge/export).

| From the bridge | Here |
|---|---|
| `start` | a stream begins: `tag`, `mediaFormat`, `customParameters.endpointId` |
| `media` | one Opus packet: `tag`, `chunk`, `timestamp` (48 kHz), `payload` (base64) |
| `ping` | answered `pong` with the same `id`; unanswered, the bridge reconnects |
| `session-end` | the conference is over, and so is the meeting, unless another bridge connects within 10 seconds or already has |
| anything else | ignored |

On a server with several bridges one of them sends the whole conference.

The bridge does not know names, only a participant's id in the room. Our Prosody module sends them on a second socket:
after `{"event":"ready"}` it sends `{"event":"participant","participant":{"endpointId":"…","name":"…"}}` for everyone
in the room, and again when a name changes. It is the name the room shows, which a guest types freely. Without the
module's names people stay unnamed.

## For the administrator of the Jitsi server

**Tell the people in the room.** No participant appears, and Jitsi shows no guest: that their words are transcribed,
and by whom, only you can tell them, before they speak.

You need Jicofo with `urlParams` in the room metadata
([jicofo #1273](https://github.com/jitsi/jicofo/pull/1273), 1 April 2026) and the videobridge and Prosody plugins of
the same Jitsi release. Use the stable release 10978 or a later one: in releases between that date and it a room's
moderator could change which room the sound is said to be from. Rooms with end-to-end encryption cannot be transcribed:
the bridge cannot open their sound. Breakout rooms and rooms of several tenants on one server are not covered.

1. Make a secret and its hash, and give only the hash to whoever runs Vexa:

   ```sh
   openssl rand -hex 32                                   # the secret
   printf %s "<the secret>" | openssl dgst -sha256        # secret_sha256
   ```

   They set, for the user whose meetings these are:

   ```sh
   VEXA_JITSI_SERVERS='[{"id":"office","owner_id":7,"host":"meet.example.org","secret_sha256":"<64 hex>","starts_by_itself":false}]'
   ```

2. Jicofo, `/etc/jitsi/jicofo/jicofo.conf`
   ([reference](https://github.com/jitsi/jicofo/blob/master/jicofo-selector/src/main/resources/reference.conf)).
   `{{MEETING_ID}}` stays as it is written:

   ```hocon
   jicofo {
     transcription {
       url-template = "wss://<vexa gateway>/jitsi-bridge/office/stream?meeting={{MEETING_ID}}"
       http-headers { "Authorization" = "Bearer <the secret>" }
     }
   }
   ```

3. Prosody: copy `mod_vexa_transcription.lua` to the folder of the Jitsi plugins
   (`/usr/share/jitsi-meet/prosody-plugins/`) and enable it on the main MUC component, beside the modules the
   [handbook](https://jitsi.github.io/handbook/docs/devops-guide/transcription/) asks for
   (`muc_meeting_id`, `room_metadata_component`):

   ```lua
   Component "conference.meet.example.org" "muc"
       modules_enabled = { --[[ what is there already ]] "muc_meeting_id"; "vexa_transcription"; }
       vexa_transcription_url = "wss://<vexa gateway>/jitsi-bridge/office"
       vexa_transcription_secret = "<the secret>"
       vexa_transcription_rooms = { "weekly", "board" }   -- left out: every room
   ```

   Every room named here, or every room when none is, has its sound sent to the gateway, which throws it away unless a
   meeting was asked for. Name the rooms you mean.

4. `config.js`: `transcription: { enabled: true }`.
5. Restart Prosody and Jicofo.

Then ask for a meeting: `POST /bots` with `{"platform": "jitsi", "meeting_url": "https://meet.example.org/weekly",
"source": "jitsi_bridge"}`. A host with neither `meet` nor `jitsi` in its name must stand in `VEXA_JITSI_HOSTS`.
Switching transcription off in the room ends the meeting.

## Not proven

No real Jitsi server has been connected yet. The tests use a stand-in made from the published messages. Open: the
Prosody module on a running server; that a participant's id in the room is the bridge's `endpointId` for every kind of client; how the sound of a person who
joins by telephone is tagged.
