# @vexa/join — the isolated meeting-joining layer

_meetings/ · module (brick) · Google Meet + MS Teams + Zoom **web client** + Jitsi Meet._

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
[`src/join-policy.bounds.json`](src/join-policy.bounds.json) (byte-equal to the invocation.v1
contract's copy, which meeting-api checks a rollout against):

| platform | field | default | what it bounds |
|---|---|---|---|
| `google_meet` | `maxKnocks` | 10 | knocks before a refusal is final (`googlemeet/refusal.ts`) |
| | `reknockBackoffMs` | `[]` | extra wait before re-knock *n* (each ≤ 120 s, total ≤ 600 s) |
| | `reknockWipe` | false | wipe site data between knocks |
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
| `retry` | `maxAttempts` | 3 | **meeting-api**: tries after a transient join failure (`lifecycle/retry.py` `RetryPolicy`, was a dataclass default) |
| | `backoffMs` | `[30000, 120000, 300000]` | **meeting-api**: wait before retry 1, 2, … |

Rows marked **meeting-api** are the control plane's joining retries, carried in the same object so one
policy states every retry of a launch; the bot receives them and ignores them. meeting-api reads them
from the policy recorded on the meeting (`meetings.data.join_control.policy`), then the legacy env, then
the default. The bot maps an admission verdict to the reason these retries key on
(`admissionOutcomeToJoinOutcome`, `services/bot/src/join-driver.ts`): `denial` → rejected (permanent),
`lobby_timeout` → timeout (transient), `join_failure` → error (transient), `auth_session_missing` →
permanent.

## Hot join control — `join-bundle`
This module also ships as a **signed, content-addressed bundle** that bots load at start, so a join
fix reaches bots without an image build. meeting-api picks, per launch, which bundle, which
`join_policy` and which bot rule runs, from one rollout document in the deployment's object store.

```
join-bundles/bundles/<sha256>.js    the bundle (esbuild CJS, playwright external)
join-bundles/bundles/<sha256>.json  its manifest: version, sha256, api, signature, key_id
join-bundles/rollout.json           join-rollout.v1 — what meeting-api reads (≤ 30 s cache)
join-bundles/rollouts/rev-<n>.json  every revision ever written; rollback reads these
```

**Trust.** The bundle is executable code. The bot downloads it only from a URL under one of the
`bundle_urls` baked into the image beside the keys (scheme, host, port and path prefix; no credentials
in the URL; the path ends in `<sha256>.js`; redirects refused), and runs it only if its sha256 matches
the invocation's, its Ed25519 signature over `join-bundle.v1\n<sha256>\n<version>\n<api>` verifies
with a key baked into the bot image (`services/bot/join-bundle-keys.json`, or a deployment's own
through the Dockerfile's `joinkeys` build context: `keys` and `bundle_urls`), its `api` equals the
baked module's `JOIN_API_VERSION`, and it loads and exports the full surface. The repository's file
has neither, so a stock image never downloads a bundle. Any failure runs the **baked-in** module and
records why (`untrusted_key`, `url_not_allowed`, `download_failed`, `too_large`, `sha256_mismatch`, `bad_signature`, `api_mismatch`,
`load_failed`, `missing_exports`, `version_mismatch`) in `meetings.data.join_bundle`.

**Commands** (`pnpm --filter @vexa/join join-bundle <cmd>`; env `JOIN_BUNDLE_BUCKET` (default
`vexa-recordings`), `JOIN_BUNDLE_S3_ENDPOINT`/`S3_ENDPOINT`, AWS credentials; uses the `aws` CLI):

```bash
join-bundle keygen --id prod-2026-12 --out ~/keys          # private.pem stays with the operator; add the public half to join-bundle-keys.json, with the store URL bots fetch from in bundle_urls
join-bundle publish --key ~/keys/prod-2026-12.pem --key-id prod-2026-12 --version meet-knock-7 --note "…"
join-bundle rollout --add-test-room google_meet:abc-defg-hij
join-bundle rollout --variant canary --bundle meet-knock-7 --test-rooms --percent 100
join-bundle rollout --variant canary --percent 10 --everyone                # widen
join-bundle rollout --variant acme --bundle meet-knock-7 --workspaces ws-acme --percent 100
join-bundle rollout --default meet-knock-7 --policy '{"google_meet":{"maxKnocks":7}}'
join-bundle rollout --default baked --bots '{"order":["own","company","guest"],"company_use":"admins"}'
join-bundle rollout --remove canary                                        # or: rollback [--to-rev n]
join-bundle status
```

Every write is validated first (named bundles exist, policies within bounds, bot rules well-formed,
every variant matches something) and lands as a new revision; `rollback` makes an earlier revision
current again (as a new rev). A launch takes the first variant whose `match` admits it
(`test_rooms`, `users`, `workspaces`, `everyone`, filtered by `platforms`) and whose `percent` bucket —
a stable hash of variant, person and meeting — it falls in; else the default. A variant's missing
`bundle`/`policy`/`bots` is the default's.

**Bot rule** (`bots`): `{"order": ["own","company","guest"], "company_use": "all"|"admins"|"none"}` —
when a request leaves the bot to us, try the person's own signed-in account, a company account the
`company_use` rule opens to them, or a guest, in that order (guest is always the last resort).

**What is recorded.** `meetings.data.join_control` — the launch's variant, why it matched, rollout
rev, bundle version/sha256, the policy and its hash, the bot rule and which kind of bot joined;
`meetings.data.join_bundle` — what the bot actually ran and any fallback reason. Compare variants:

```sql
select data->'join_control'->>'variant' v, data->'join_bundle'->>'source' ran, count(*),
       avg((data->'status_transition' @> '[{"to":"active"}]')::int) admitted,
       mode() within group (order by data->>'reason') top_reason
from meetings where created_at > now() - interval '1 day' and data ? 'join_control' group by 1, 2;
```

**Switching it on.** meeting-api `VEXA_JOIN_CONTROL=on` together with a bot image that reads
invocation.v1 `joinPolicy`/`joinBundle` (an older bot refuses them). meeting-api presigns bundle URLs
with its store credentials; `VEXA_JOIN_BUNDLE_S3_ENDPOINT` names the address bots reach the store at
when it differs. Off, spawns are unchanged.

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
