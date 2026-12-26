# jitsi-bridge

The source `jitsi_bridge`: a self-hosted Jitsi's videobridge sends each participant's Opus packets to meeting-api, and
this folder reads them from the meeting's Redis stream. Nothing joins the room. The door, the protocol with its links,
the setup of the Jitsi server and what is not proven are in
`meetings/meeting-api/vexa_meeting_api/platforms/jitsi_bridge/README.md`.

| File | Why it exists |
|---|---|
| `index.ts` | makes the source from a launch: `source.grant.stream` names the stream |
| `bridge.ts` | join, capture and end; places the packets in time, tells names and gaps |
| `entries.ts` | the entries meeting-api writes |
| `opus.ts` | Opus to 16 kHz mono, one decoder a stream (`opus-decoder`, MIT; libopus, BSD-3-Clause) |
| `tests/` | the source against a scripted stream with real Opus packets |

- **Join** waits for the bridge's first connection, as long as a bot would wait in a lobby. Then the meeting is active.
- **One channel** is one stream of sound of one participant. The person's key is the participant's id in the room.
- **End:** the bridge says it is over and none connects again within 10 seconds (a server with several bridges may
  hand the conference to another), or nothing at all is heard of it for 90 seconds; it comes back
  after a broken connection within 30.
- **Lost sound** of a second or more is told as a gap. A pause, when the bridge sends nothing, is none.
