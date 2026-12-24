# join — getting the bot into the meeting, and saying why when it did not get in

The orchestrator asks for a join through its `JoinDriver` port. This folder picks the join module the launch
runs, drives it, holds the browser to the meeting's hosts, and turns a join that did not end in admission
into typed evidence and one picture.

| File | Why it exists |
|---|---|
| `driver.ts` | The `JoinDriver` port over `@vexa/join`: join, wait for admission, watch for removal, leave. |
| `free-memory.ts` | How much memory the container may still take: a second page is not opened without room for it. |
| `second-entry.ts` | A Teams call without a sound stream while others are shown speaking: when the bot asks to enter again, and when it takes that back. |
| `loader.ts` | Which `@vexa/join` this launch runs: the signed bundle its hot configuration names, or the module in the image. |
| `policy.ts` | The deployment's knock settings as a join policy, with the launch's hot policy on top. |
| `navigation.ts` | Where the bot's browser may go, for every bot, guest or signed in. |
| `navigation-guard.ts` | That rule held in the browser: first requests, redirects and landings. |
| `evidence.ts` | The typed reason a join failed, named where it is seen. |
| `screenshot.ts` | The one picture of a failed join, sent to meeting-api. It cannot change how the join ended. |
