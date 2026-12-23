# @vexa/join — the isolated meeting-joining layer

_meetings/ · module (brick) · Google Meet + MS Teams + Zoom **web client** + Jitsi Meet + Nextcloud Talk + Yandex Telemost._

**One concern:** drive a browser into a meeting and report its **admission verdict** —
nothing else. The embedder hands in a logged-in (or guest) Playwright `Page`; the brick
runs the platform's join flow and resolves once **admitted / rejected / timed-out**. It
**never** records, transcribes, talks to redis, or calls the meeting-api — those live
outside this boundary (`_host.ts` is the only seam, and it imports nothing but Node
builtins, so the package is provably standalone).

## Surface (front door — `src/index.ts`, P6)
- `joinMeeting(page, opts): Promise<{admitted, state}>` — the main entry; infers platform from the URL or takes `opts.platform`.
- `resolvePlatform(url)`, per-platform `join*/waitFor*Admission/leave*/start*RemovalMonitor`.
- `JOIN_BROWSER_ARGS` / `getJoinBrowserArgs()` — the canonical launch flags (so join↔bot flags never drift), including the English pin (`--lang=en-US`, `--accept-lang=en-US,en`).
- `PINNED_UI_LOCALE`, `checkUiLocale`, `UiLocaleMismatchError` (`UI_LOCALE_MISMATCH`) — the bot's UI is pinned to English and checked after the meeting page loads; a failed join on a non-English page is typed `ui_locale_mismatch` (`src/shared/ui-locale.ts`).
- `setHooks`, `startDebugView`; types `BotConfig`, `Hooks`, `JoinState`, `JoinOptions`, `JoinResult`.
- `DEFAULT_JOIN_POLICY`, `normalizeJoinPolicy`, `setJoinPolicy`, `joinPolicy`, `JOIN_API_VERSION`, `JOIN_BUNDLE_VERSION` — the join_policy and bundle surface below.

## join_policy — every retry and timeout in one object
The module reads its knobs from ONE object and nothing else — no module constants, no env.
`joinMeeting(page, {…, joinPolicy})` sets it for the run (`setJoinPolicy`); each flow reads
`joinPolicy()`. Missing fields are the defaults; a field outside its bounds keeps the default and is
named in the run's log. Fields, defaults and bounds live in one table,
[`src/join-policy.bounds.json`](src/join-policy.bounds.json) (read by
meeting-api too, which checks a rollout against it):

| platform | field | default | what it bounds |
|---|---|---|---|
| `google_meet` | `maxKnocks` | 10 | knocks before a refusal is final (`googlemeet/refusal.ts`) |
| | `reknockBackoffMs` | `[]` | extra wait before re-knock *n* (each ≤ 120 s, total ≤ 600 s) |
| | `reknockWipe` | false | wipe site data between knocks |
| | `maxRequests` | 1 | requests a host may see per join: above 1 the bot asks again after Meet ends an unanswered request (about 10 min), while the lobby budget lasts; 1 = off |
| | `selectorPollMs` | 300 | pre-join selector poll (`googlemeet/join.ts`) |
| | `ctaScanGraceMs` | 8000 | grace for the join CTA scan |
| | `nameInputTimeoutMs` | 120000 | wait for the guest name input |
| `teams` | `avModalTries` | 6 | audio/video modal dismiss attempts (`msteams/join.ts`) |
| `zoom` | `permissionDialogTries` | 3 | permission dialog attempts (`zoom/join.ts`) |
| | `admissionCheckTries` | 3 | admission checks (`zoom/admission.ts`) |
| | `hostNotStartedMaxWaitMs` | 600000 | wait for a host who has not started |
| `jitsi` | `admissionCheckTries` | 3 | admission checks (`jitsi/admission.ts`) |
| `google_meet` | `respawnPods` | 3 | **meeting-api**: bot pods per meeting after a Meet refusal, the first included; 1 = off (`lifecycle/meet_respawn.py`, was env `VEXA_MEET_RESPAWN_PODS`) |
| | `respawnDelaysMs` | `[30000, 60000]` | **meeting-api**: wait before pod 2, 3, … (was `VEXA_MEET_RESPAWN_DELAYS_S`) |
| | `respawnWindowMs` | 900000 | **meeting-api**: no pod starts later than this after the first (was `VEXA_MEET_RESPAWN_WINDOW_S`) |

Rows marked **meeting-api** are the control plane's joining retries, carried in the same object so one
policy states every retry of a launch; the bot receives them and ignores them. meeting-api reads them
from the policy recorded on the meeting (`meetings.data.bot_hot.join_policy`), then its env, then
the default. The bot maps an admission verdict to the reason these retries key on
(`admissionOutcomeToJoinOutcome`, `meetings/bot/src/join-driver.ts`): `denial` → rejected (permanent),
`lobby_timeout` → timeout (transient), `join_failure` → error (transient), `auth_session_missing` →
permanent, `meeting_not_found` → permanent.

## Hot bundle
This module also ships as a signed bundle a bot loads at start, so a join fix reaches bots without an
image build. `JOIN_API_VERSION` (`src/index.ts`) versions the surface the bot relies on: raise it when an
export the bot uses changes shape or goes away, or when an older bundle would take joining behaviour away.
It is 3 since Vexa 1.0: a bundle signed for 1 or 2 is refused (`api_mismatch`) and the bot runs its own code. Publishing, trust and rollout:
[`bot-hot.v1`](../../../shared/contracts/bot-hot.v1/README.md).

## Depends on
`playwright` (the `Page`/automation) + Node builtins only. `playwright-extra` +
`puppeteer-extra-plugin-stealth` are used by the debug harness (`scripts/`); `jsdom` is
test-only (real CSS engine for the no-browser fixtures + the selector-validity gate).
Verified by `pnpm --filter @vexa/join check:isolation` (gate:isolation, P2). CommonJS by
design — see `tsconfig.json`; ESM consumers import it via Node interop.

## Selector conventions
Selector validity is **per execution context**, not per engine: Playwright engines
(`text=`, `:has-text()`) exist only on the locator side; anything shipped into
`page.evaluate` runs through `document.querySelector` and must be **plain CSS**. Declare
browser-context arrays in `browserContextSelectorArrays` (per-platform `selectors.ts`) so
`src/shared/selector-validity.test.ts` CSS-parses them; text-labelled buttons are
`{ text: … }` matcher fields, matched in-page against `textContent`. The one canonical
in-page leave clicker (`src/shared/leave-click.ts`, `leaveBrowserClick`) is shared across
platforms — Google Meet and MS Teams both serialize it through `page.evaluate` — so the
walker cannot drift between the injected hook and the direct leave.

## Prove it
- `pnpm --filter @vexa/join build` · `pnpm --filter @vexa/join test` (L1/L2 admission oracle — DOM fixtures, no browser)
- Live smoke (on a VM): `Dockerfile.debug` + noVNC — see `scripts/` and the `Makefile`.

## Native backend

`@vexa/join/node` exports `createSdkJoinSession(runtime, config, options)` and its port/types. Inject a `NativeJoinPort` from the host. The module resolves admission only on `in_meeting`, observes waiting/failure/removal, applies the admission deadline and supports cancellation and idempotent leave. It owns no native process and never disposes the shared session. The host stops capture, leaves through join, then disposes its runtime. SDK capture is a separate responsibility and is not implemented here. The existing browser API remains compatible.
