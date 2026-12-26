# meetings/bot/modules — the bricks

The meetings-domain bricks: one concern each, behind a contract, composed by
the bot and the desktop host. A brick imports **contracts** and other bricks' **published
packages** (`@vexa/*`, never their `src/`) and third-party deps — never `meetings/`,
never another brick's internals (`gate:isolation`, P2). Services import bricks.

**Shared**

| Brick | Concern |
|---|---|
| [capture-codec](capture-codec/) | the shared capture wire codec: binary audio frame + JSON events (pure) |
| [buffer](buffer/) | LocalAgreement-N confirmation core (pure) |
| [whisper](whisper/) | `transcription.v1` egress: PCM window → Whisper segments |
| [no-image-backend](no-image-backend/) | stands in for `sharp` so the mixed lane's transformers loads without libvips (LGPL) |

**Joining**

| Brick | Concern |
|---|---|
| [join](join/) | drives a browser page into a meeting and reports the admission verdict (Google Meet, Teams, Zoom web, Jitsi) |
| [remote-browser](remote-browser/) | a persistent browser whose signed-in session is saved and restored |

**Capture** (runs in the meeting page, except the SDK one)

| Brick | Concern | Emits |
|---|---|---|
| [gmeet-capture](gmeet-capture/) | Google Meet per-channel audio and the name bound to it | `gmeet-capture.v1` |
| [mixed-capture-core](mixed-capture-core/) | one mixed audio stream, shared by the mixed-lane platforms | `mixed-capture.v1` audio |
| [teams-capture](teams-capture/) | Teams active-speaker hints and chat | `mixed-capture.v1` hints |
| [zoom-capture](zoom-capture/) | Zoom web active-speaker hints and chat | `mixed-capture.v1` hints |
| [jitsi-capture](jitsi-capture/) | Jitsi active-speaker hints and chat | `mixed-capture.v1` hints |
| [zoom-sdk-capture](zoom-sdk-capture/) | native Zoom SDK audio, per participant by default | capture frames |

**Transcription**

| Brick | Concern | In → out |
|---|---|---|
| [gmeet-pipeline](gmeet-pipeline/) | channel-routed transcription | `gmeet-capture.v1` → `transcript.v1` |
| [mixed-pipeline](mixed-pipeline/) | transcription over one mixed stream | `mixed-capture.v1` → `transcript.v1` |

**Recording**

| Brick | Concern | Emits |
|---|---|---|
| [record-chunker](record-chunker/) | drives the page's `MediaRecorder` into base64 chunks | `recording.v1` chunks |
| [recording](recording/) | acquires audio, uploads chunks, assembles the master | `recording.v1` |
