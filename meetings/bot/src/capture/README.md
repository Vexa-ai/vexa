# capture

Everything that crosses between the meeting page and the bot's Node process after the bot is in the
meeting. Audio, speaker evidence and chat come in; speech and chat lines go out.

The page side runs the capture script (`window.VexaBrowserUtils`), which this folder loads but does not
contain. Values cross as plain data through functions named `__vexa*`.

| File | Why it exists |
|---|---|
| `bridge.ts` | The bridge itself: launches the browser, installs the page callbacks for each lane, turns what they send into frames, hints and records, and carries speech and chat back into the page. |
| `capture-loader.ts` | Which capture script this launch injects: the signed bundle its hot configuration names, or the file in the image. |

Tests of what runs inside the page are in `page/tests/`; those that need a real Chromium are named `*.boundary.test.ts`.
