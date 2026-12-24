# participant-audio.v1 goldens

One file per message, `<Shape>.<case>.json`; the prefix names the `$def` it conforms to (`../validate.mjs`).

- `Accept.proof.json` — the receiver's first message, with the proof of `Vector.connection.json`.
- `Hello.google_meet.json`, `Bye.end.json` — the first and the last message of a meeting.
- `StreamOpened.person.json`, `StreamOpened.zoom-unnamed.json`, `StreamOpened.unattributed.json` — a named participant, a
  participant whose name is not known yet, and a track whose speaker is not known.
- `StreamOpened.platform-named.json` — a participant whom the platform itself names.
- `StreamNamed.corrected.json` — a name that replaces an earlier one.
- `StreamClosed.participant-refused.json` — a stream ended because somebody may not be sent.
- `Gap.slow.json` — sound a slow receiver did not get.
- `Vector.connection.json` — a secret, a challenge and samples with the signature, proof and bytes they must give.
