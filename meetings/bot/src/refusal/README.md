# refusal

One gate between a meeting's captured sound and everything that copies, sends or stores it.

| File | Why it exists |
|---|---|
| `gate.ts` | The gate: a frame is offered once, and everyone who wants sound reads what passed. |

Sound enters at two places: `capture/frame-intake.ts` for a meeting page, and `wiring/meeting-backend.ts` for a
meeting without one. A third place that takes sound must offer it here too.

**What it does today.** It passes everything until it is closed, and nothing closes it yet. The recording of a
meeting page is a separate mix that the page makes; it does not pass through this gate. A call and a voice note
have capture of their own and do not pass through it either.

**What a consumer owes.** Read frames only from `onPass` and never change their samples. On `onRefusal`, drop at once
whatever is still in memory for those `isOut` names; do not send it to finish a sentence.
