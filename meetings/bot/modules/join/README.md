# @vexa/join: get a bot into a meeting

**One idea:** drive a browser page into a meeting and report the admission verdict: admitted, turned away, or timed out. Nothing else. The module does not record, transcribe or call any service. The embedder hands in a Playwright `Page`, as a guest or signed in, and watches through hooks; `src/_host.ts` is the only seam.

Platforms: Google Meet, Microsoft Teams, the Zoom web client, Jitsi Meet, Nextcloud Talk. One more backend joins Zoom through a native SDK session the host injects.

## Surface (`src/index.ts`)
- `joinMeeting(page, opts): Promise<{admitted, state}>` — the main entry; infers platform from the URL or takes `opts.platform`.
- `resolvePlatform(url)`, per-platform `join*/waitFor*Admission/leave*/start*RemovalMonitor`.
- `JOIN_BROWSER_ARGS` / `getJoinBrowserArgs()` — the canonical launch flags (so join↔bot flags never drift), including the English pin (`--lang=en-US`, `--accept-lang=en-US,en`).
- `PINNED_UI_LOCALE`, `checkUiLocale`, `UiLocaleMismatchError` (`UI_LOCALE_MISMATCH`) — the bot's UI is pinned to English and checked after the meeting page loads; a failed join on a non-English page is typed `ui_locale_mismatch` (`src/shared/ui-locale.ts`).
- `setHooks`, `startDebugView`; types `BotConfig`, `Hooks`, `JoinState`, `JoinOptions`, `JoinResult`.
- `DEFAULT_JOIN_POLICY`, `normalizeJoinPolicy`, `setJoinPolicy`, `joinPolicy`, `JOIN_API_VERSION`, `JOIN_BUNDLE_VERSION` — the join_policy and bundle surface below.

## The tree

```
join/
  package.json            four entry points: ".", "./node", "./url-redaction", "./screenshot-dir"
  Dockerfile.env          the environment a join runs in (browser, display, input); the bot's image builds FROM it
  Makefile                watch a real join live: make debug / debug-cloud / debug-rate / check
  debug/                  the live debug harness, never shipped
    Dockerfile  entrypoint.sh   the environment image plus this module; starts a display and runs one join
    package-lock.json     the packages of ../package.json locked for npm: this image installs with npm, the workspace with pnpm
    join.ts               one real join against a meeting link, browser kept open to watch
    rate.sh               repeated joins at a fixed gap: where does the platform start refusing this address?
  scripts/check-isolation.js    fails when a file in src/ imports anything but the declared dependencies
  src/
    index.ts              the public surface, and its version
    node.ts               the public surface of the native backend
    join-meeting.ts       joinMeeting: one page, one meeting, one verdict
    platforms.ts          which platform a URL names, and each platform's join-then-wait flow
    _host.ts              the contract with the embedder: config, hooks, state reports, logger
    policy.ts             join_policy: every retry, wait and timeout, merged over bounded defaults
    join-policy.bounds.json   its fields, defaults and bounds (also read by the meetings API)
    browser-args.ts       the browser launch flags a join needs
    shared/               what more than one platform uses
      admission.ts          AdmissionError and its outcomes
      escalation.ts         when a join looks stuck, ask for a person, once
      debug-view.ts         the live view of the bot's browser (VNC, noVNC, CDP), for debug sessions only
      navigation.ts         open the meeting page, again when only the network failed
      checkpoint.ts         the pictures a Google Meet join takes; one that fails never ends a join
      screenshot-dir.ts     where they go: VEXA_SCREENSHOT_DIR
      leave-click.ts        the one leave click that runs inside the page
      notice.ts             where a page's own notice of the end can stand: never in the chat
      ui-locale.ts          the English pin and the check that the page obeyed it
      url-redaction.ts      a meeting link with its secrets masked, for logs and errors
      meeting-url-redaction-vectors.json   the cases it and its Python twin must both pass
    googlemeet/           see googlemeet/README.md
    msteams/              see msteams/README.md
    zoom/                 the Zoom web client, see zoom/README.md
    jitsi/                Jitsi Meet on whatever host the link names, see jitsi/README.md
    nextcloudtalk/        Nextcloud Talk as a signed-in user, see nextcloudtalk/README.md
    zoom-sdk/session.ts   admission, leave and removal over a native Zoom session the host injects
```

Every browser platform has the same five parts, read in this order: `join.ts` (reach the lobby), `admission.ts` (wait for the verdict), `leave.ts`, `removal.ts` (watch once inside), `selectors.ts` or a `selectors/` folder (everything read off the page, as tables). A file beyond these is something that platform alone needs.

Each folder's tests are in its own `tests/`, named for the file they test. `scripts/run-tests.mjs` of the bot finds them: a new test cannot be left out.

## Reading order

`src/index.ts` → `src/join-meeting.ts` → `src/platforms.ts` → `src/_host.ts` → `src/shared/admission.ts` (how a join fails) → one platform folder. Jitsi is the shortest.

## How a join ends

`joinMeeting` resolves `{ admitted: true, state: "admitted" }`, or throws. A typed `AdmissionError` carries an outcome, and the embedder decides from the outcome, never from the message:

| Outcome | Meaning | Retry later? |
|---|---|---|
| `denial` | a host turned the bot away, or the platform refused it | no |
| `lobby_timeout` | the bot asked to join and nobody answered in time | yes |
| `join_failure` | the bot never reached the lobby | yes |
| `auth_session_missing` | a signed-in join found a signed-out browser profile | no |
| `meeting_not_found` | the platform knows no meeting behind the link | no |

A join that fails on a page rendered in another language is thrown as `UiLocaleMismatchError` (`join_failure`, reason `ui_locale_mismatch`): the English detectors cannot read that page, so their verdict is not reported as the host's.

## join_policy — every retry and timeout in one object
The module reads its knobs from ONE object and nothing else — no module constants, no env.
`joinMeeting(page, {…, joinPolicy})` sets it for the run (`setJoinPolicy`); each flow reads
`joinPolicy()`. Missing fields are the defaults; a field outside its bounds keeps the default and is
named in the run's log. Fields, defaults and bounds live in one table,
[`src/join-policy.bounds.json`](src/join-policy.bounds.json) (read by
meeting-api too, which checks a rollout against it). A row's `under` names the field it must stay
below: a pair out of order gives the defaults of both. A meeting-api that does not know a row refuses a
rollout that names it, so update meeting-api before publishing one:

| platform | field | default | what it bounds |
|---|---|---|---|
| `google_meet` | `maxKnocks` | 10 | knocks before a refusal is final (`googlemeet/refusal.ts`) |
| | `reknockBackoffMs` | `[]` | extra wait before re-knock *n* (each ≤ 120 s, total ≤ 600 s) |
| | `reknockWipe` | false | wipe site data between knocks |
| | `maxRequests` | 1 | requests a host may see per join: above 1 the bot asks again after Meet ends an unanswered request (about 10 min), while the lobby budget lasts; 1 = off |
| | `selectorPollMs` | 300 | pre-join selector poll (`googlemeet/lobby-wait.ts`) |
| | `ctaScanGraceMs` | 8000 | grace for the join CTA scan |
| | `nameInputTimeoutMs` | 120000 | wait for the guest name input |
| | `joinButtonTimeoutMs` | 60000 | wait for a guest's join button (`googlemeet/guest-lobby.ts`) |
| | `signedInLobbySettleMs` | 5000 | pause for the signed-in lobby to load before it is checked (`googlemeet/signed-in-lobby.ts`) |
| | `signedInJoinButtonTimeoutMs` | 30000 | wait for a signed-in bot's join button |
| | `ctaScanEveryPolls` | 5 | polls between two scans for the join button (`googlemeet/lobby-wait.ts`) |
| | `admissionPollMs` | 2000 | time between two reads of the page while waiting to be let in (`googlemeet/admission.ts`) |
| | `requestMinBudgetMs` | 60000 | least lobby time that must be left to ask a host again (`googlemeet/refusal.ts`) |
| | `requestMinOpenMs` | 120000 | least time a request must have been open to ask again after it |
| | `captchaSolveMs` | 120000 | time for a person to solve a captcha before the refusal is final (`googlemeet/rejection.ts`) |
| | `removalReads` | 2 | reads in a row that must show the bot removed (`googlemeet/removal.ts`) |
| `teams` | `avModalTries` | 6 | audio/video modal dismiss attempts (`msteams/join-now.ts`) |
| | `continueButtonTimeoutMs` | 10000 | wait for "Continue on this browser" (`msteams/prejoin-ready.ts`) |
| | `prejoinReadyTimeoutMs` | 45000 | wait for the pre-join page to be ready |
| | `nameInputTimeoutMs` | 5000 | wait for the name field (`msteams/prejoin-setup.ts`) |
| | `joinNowEnableTimeoutMs` | 10000 | wait for "Join now" to become usable (`msteams/join-now.ts`) |
| | `joinNowRetryTimeoutMs` | 10000 | time limit of a repeated press of "Join now", also the one after Teams' audio/video question |
| | `admissionPollMs` | 2000 | time between two reads of the page while in the lobby (`msteams/admission.ts`) |
| | `transitionTimeoutMs` | 30000 | wait for the lobby or the meeting to show after "Join now" |
| `zoom` | `permissionDialogTries` | 3 | permission dialog attempts (`zoom/join.ts`) |
| | `admissionCheckTries` | 3 | admission checks (`zoom/admission.ts`) |
| | `hostNotStartedMaxWaitMs` | 600000 | wait for a host who has not started |
| | `hostNotStartedRetryMs` | 15000 | time between two tries to open such a meeting; must stay under `hostNotStartedMaxWaitMs` |
| | `prejoinPollMs` | 500 | time between two reads of the pre-join page |
| | `nameInputTimeoutMs` | 30000 | wait for the name field |
| | `portalNameInputTimeoutMs` | 300000 | the same on an organisation's own portal, where a person may have to sign in |
| | `appOnlySettleMs` | 8000 | how long the page must offer only the desktop app before the join gives up |
| | `signedOutAfterMs` | 8000 | how long the sign-in page must stand before the saved session counts as ended |
| | `joinEnableTimeoutMs` | 8000 | wait for "Join" to become usable |
| | `humanGateTimeoutMs` | 900000 | the same in a debug session while a captcha or a sign-in wall waits for a person; without its live view nobody can clear it, and the wait above applies |
| | `admissionPollMs` | 2000 | time between two reads of the page while waiting to be let in (`zoom/admission.ts`) |
| | `removalMisses` | 3 | reads in a row without the meeting that count as removed (`zoom/removal.ts`) |
| | `removalGraceMs` | 20000 | time after the start of the watch in which nothing counts as removed |
| `jitsi` | `admissionCheckTries` | 3 | admission checks (`jitsi/admission.ts`) |
| | `guestEntryTimeoutMs` | 6000 | wait for a guest-entry page (`jitsi/join.ts`) |
| | `prejoinTimeoutMs` | 15000 | wait for the pre-join screen or the meeting |
| | `passwordPromptTimeoutMs` | 5000 | wait for a password prompt; also how long the prompt may stay up after the password was submitted before the room counts as refusing it, never less than 5 s (`jitsi/password.ts`) |
| | `admissionPollMs` | 2000 | time between two reads of the page while waiting to be let in (`jitsi/admission.ts`) |
| | `removalMisses` | 3 | reads in a row without the meeting that count as removed (`jitsi/removal.ts`) |
| | `notJoinedReads` | 2 | the same when Jitsi itself says it is not joined |
| | `removalGraceMs` | 20000 | time after the start of the watch in which nothing counts as removed |
| `nextcloud_talk` | `admissionPollMs` | 2000 | time between two reads of the room while waiting to be let in (`nextcloudtalk/admission.ts`) |
| | `removalReads` | 2 | reads in a row that must show the call gone (`nextcloudtalk/removal.ts`) |
| | `removalGraceMs` | 10000 | time after the start of the watch in which nothing counts as removed |
| `google_meet` | `respawnPods` | 3 | **meeting-api**: bot pods per meeting after a Meet refusal, the first included; 1 = off (`bots/lifecycle/meet_respawn`, was env `VEXA_MEET_RESPAWN_PODS`) |
| | `respawnDelaysMs` | `[30000, 60000]` | **meeting-api**: wait before pod 2, 3, … (was `VEXA_MEET_RESPAWN_DELAYS_S`) |
| | `respawnWindowMs` | 900000 | **meeting-api**: no pod starts later than this after the first (was `VEXA_MEET_RESPAWN_WINDOW_S`) |

Rows marked **meeting-api** are the control plane's joining retries, carried in the same object so one
policy states every retry of a launch; the bot receives them and ignores them. meeting-api reads them
from the policy recorded on the meeting (`meetings.data.bot_hot.join_policy`), then its env, then
the default. The bot maps an admission verdict to the reason these retries key on
(`admissionOutcomeToJoinOutcome`, `meetings/bot/src/join/`): `denial` → rejected (permanent),
`lobby_timeout` → timeout (transient), `join_failure` → error (transient), `auth_session_missing` →
permanent, `meeting_not_found` → permanent.

## Hot bundle
This module also ships as a signed bundle a bot loads at start, so a join fix reaches bots without an
image build. `JOIN_API_VERSION` (`src/index.ts`) versions the surface the bot relies on: raise it when an
export the bot uses changes shape or goes away, or when an older bundle would take joining behaviour away.
It is 3 since Vexa 0.15: a bundle signed for 1 or 2 is refused (`api_mismatch`) and the bot runs its own code. Publishing, trust and rollout:
[`bot-hot.v1`](../../../shared/contracts/bot-hot.v1/README.md).

## Depends on

`playwright` and Node builtins. `playwright-extra` and its stealth plugin are used by `debug/` only, `jsdom` by tests only. CommonJS by design (see `tsconfig.json`); ESM consumers import it through Node interop.

## Selectors: two kinds

A selector handed to Playwright may use its text engines (`text=`, `:has-text()`). A selector sent into the page runs through `document.querySelector` and must be plain CSS; there, a button known by its label is a `{ text: … }` matcher. Declare in-page lists in `browserContextSelectorArrays` of the platform's `selectors.ts`, so `src/shared/tests/selector-validity.test.ts` parses them as CSS.

## Native backend

`@vexa/join/node` exports `createSdkJoinSession(runtime, config, options)` and its port/types. Inject a `NativeJoinPort` from the host. The module resolves admission only on `in_meeting`, observes waiting/failure/removal, applies the admission deadline and supports cancellation and idempotent leave. It owns no native process and never disposes the shared session. The host stops capture, leaves through join, then disposes its runtime. SDK capture is a separate responsibility and is not implemented here. The existing browser API remains compatible.

## Verify

```bash
pnpm --filter @vexa/join build
pnpm --filter @vexa/join test
```

A real join, watched live, on a machine with Docker: `make debug URL=…` in this folder.
