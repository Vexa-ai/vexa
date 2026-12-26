# googlemeet

Knock on a Google Meet, wait to be let in, notice being removed, leave.

The folder follows the bot's path through one meeting. Each file is one stop on that path, and every way a stop can fail has a name.

## The tree

```
googlemeet/
  index.ts              the one door: what the join driver imports
  join.ts               one knock: open the meeting, pass the lobby, press the join button
  guest-lobby.ts        the lobby as a guest: «Continue as guest», the name, mute, ask to join
  signed-in-lobby.ts    the lobby as a signed-in account; a signed-out profile fails here
  not-found.ts          Meet knows no meeting with this code
  lobby-wait.ts         wait for a control by an ordered selector list; say what was there on a miss
  lobby-cta-scan.ts     find the join button without knowing the language (diagnostic only)
  lobby-input.ts        press and type: real pointer events, or the browser's own
  refusal.ts            Meet refusing the knock itself, and knocking again
  admission.ts          after the knock: wait until in the call, or say why not
  admission-signals.ts  the single reads: in the call, in the waiting room, knock expired
  rejection.ts          whose "no" a page is: the host's, an error page's, an unsolved captcha's
  join-notice.ts        a prompt over the call: answer a notice, hold on a real question
  removal.ts            notice the bot is no longer in the call
  leave.ts              finish the recording, tell the control plane, press leave
  selectors/
    index.ts            every selector, and which lists run inside the page
    lobby.ts            name field, guest step, mute toggles, join buttons
    admission.ts        admitted, waiting, refused, turned down, expired, notices
    in-call.ts          participants, speaking, removal, the microphone, the leave button
  tests/                each file's tests
  humanized/            real pointer and keyboard input along recorded-style paths (own README)
```

Each file's tests are in `tests/`, named for it; `humanized/` has its own.

## Reading order

1. `index.ts`: the seven names the rest of the bot uses.
2. `join.ts`: the knock, top to bottom in about twenty lines.
3. `guest-lobby.ts` or `signed-in-lobby.ts`: the two ways through the lobby.
4. `refusal.ts`: why one join may be several knocks.
5. `admission.ts`: the wait, and the fixed order it reads the page in.
6. `removal.ts`, `leave.ts`: the end of the call.

## How a join can end

| End | Outcome | Raised in |
|---|---|---|
| In the call | returns | `admission.ts` |
| Meet knows no such meeting | `meeting_not_found` | `not-found.ts` |
| Profile signed out | `auth_session_missing` | `signed-in-lobby.ts` |
| Name field will not hold the bot's name | error starting `google_meet_name_not_set` | `guest-lobby.ts` |
| A lobby control never appeared | error starting `Could not locate …` | `lobby-wait.ts` |
| Meet refused every knock | `denial`, message starting `google_meet_join_refused` | `refusal.ts` |
| The host said no, an error page, or a captcha left unsolved | `denial` | `admission.ts` (verdict from `rejection.ts`) |
| Meet ended an unanswered knock, or nobody answered before the time ran out | `lobby_timeout` | `admission.ts` |
| Nothing recognisable at the end | `join_failure` | `admission.ts` |

## What depends on what

`join.ts` uses the two lobby files; they use `lobby-wait.ts`, `lobby-input.ts` and `refusal.ts`. `admission.ts` uses `refusal.ts`, `rejection.ts`, `join-notice.ts` and `admission-signals.ts`. Everything reads `selectors/`; `selectors/` imports nothing but a type. Outside the folder, files use the bot's host hooks (`../_host`), the join policy (`../policy`) and what all platforms share (`../shared`). No file here imports another platform.
