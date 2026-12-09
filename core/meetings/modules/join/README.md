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
- `JOIN_API_VERSION` — the version of this surface as an embedder calls it; a join bundle loads only into a bot built for the same version (see Hot updates below).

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

## Hot updates: join bundles

A join fix or experiment reaches running deployments without a bot image build: this module is
built into one signed file (a **join bundle**) that a new bot downloads, verifies and runs in place
of the copy in its image. The image's own copy stays the fallback for every failure.

**How it fits together**
- `join-bundle publish` runs this module's tests, builds `src/index.ts` with esbuild into one
  CommonJS file (playwright stays the image's), signs `vexa-join-bundle.v1\n<sha256>\n` with an
  ed25519 key and uploads `<prefix><sha256>.js` + `.json` (manifest) to the deployment's recordings
  bucket. Same tree, same bytes, same id (the first 16 hex characters of the sha256).
- `join-bundle rollout` edits `<prefix>rollout.json` (`join-rollout.v1`). meeting-api reads it on
  each spawn (at most every 10 s, `bot_spawn/join_bundle.py`) and, when a rule picks a bundle, puts
  `joinBundle {id, url (presigned), sha256, sig}` in the bot's invocation.
- The bot (`services/bot/src/join-module.ts`) runs the bundle only when its URL is under a prefix
  the image trusts, its bytes hash to `sha256`, `sig` verifies under a key in
  `services/bot/join-bundle-trust.json` (baked into the image), and its `JOIN_API_VERSION` and
  exports match the image's. Otherwise it runs the baked-in join and reports why.
- The row records both sides: `meeting.data.join_bundle_selection` (what the rule picked) and
  `meeting.data.join_bundle` (what the bot ran: `version` = bundle id or `baked-in`, and
  `fallback_reason` when a requested bundle was refused).

Neither meeting-api nor anyone with bucket access can make a bot run unsigned code; only the
holder of the signing key can. Rolling back never needs the key.

**Setup (once per deployment)**
- meeting-api: `VEXA_JOIN_BUNDLE_PREFIX=join-bundles/` (unset = off; every bot runs its own join).
- The bot image must know `joinBundle` (an older bot refuses an invocation carrying it) and trust
  the publishing key: its public half in `services/bot/join-bundle-trust.json` `keys`. The bucket's
  URL prefixes for Vexa's hosted buckets are in the same file; another deployment adds its own with
  the bot environment's `VEXA_JOIN_BUNDLE_URL_PREFIXES` (comma-separated, each ending in `/`).
- A signing key: `pnpm --filter @vexa/join join-bundle keygen --out <file>` writes the private key
  (0600) and prints the trust-file entry. Keep the private key in the secrets store, never here.

**The operator's environment** (the CLI reads it; nothing is printed):
`JOIN_BUNDLE_S3_ENDPOINT`, `JOIN_BUNDLE_S3_BUCKET`, `JOIN_BUNDLE_S3_REGION` (default `us-east-1`),
`JOIN_BUNDLE_S3_ACCESS_KEY`, `JOIN_BUNDLE_S3_SECRET_KEY`, `JOIN_BUNDLE_PREFIX` (default
`join-bundles/`), and for `publish` `JOIN_BUNDLE_SIGNING_KEY` (path to the private key).

**Publish** (tests ~1 min, then build, sign, upload; prints the manifest and the id):

```bash
pnpm --filter @vexa/join join-bundle publish
```

`--skip-tests` skips the tests; `--dry-run --out DIR` writes the signed files locally instead.

**Roll out** — `join-bundle rollout <id|baked> <rule> [--name N] [--platform P,…] [--by meeting|user]`:

| Rule | Picks |
|---|---|
| `rooms=abc-defg-hij,…` | these native meeting ids: our own test rooms |
| `users=12,34` / `workspaces=w1,…` | these people or workspaces |
| `percent=N` | N% of meeting rooms (`--by user`: N% of people), stable across respawns |
| `default` | every spawn no rule matches |

Rules are checked in order and the first match wins; a rule's `--name` (default: the rule's key)
replaces the rule of that name. `baked` as the target pins the match to the image's own join (an
A/B control arm). Examples:

```bash
pnpm --filter @vexa/join join-bundle rollout 8711f167551a54c1 rooms=abc-defg-hij --name test-rooms
pnpm --filter @vexa/join join-bundle rollout 8711f167551a54c1 percent=10 --platform google_meet --name meet-ab
pnpm --filter @vexa/join join-bundle unroll meet-ab        # drop one rule
pnpm --filter @vexa/join join-bundle rollback              # every new bot on its image's join
pnpm --filter @vexa/join join-bundle status                # the document as it stands
```

Each write bumps `revision` and keeps a copy at `<prefix>rollout-history/<revision>.json`. New
spawns see a change within 10 s; a running bot keeps the module it started with.

**Compare versions** (from the prod database, read-only):

```sql
with runs as (
  select m.created_at,
         coalesce(m.data->'join_bundle'->>'version', 'no report') as ran,
         m.data->'join_bundle'->>'fallback_reason'                 as fallback,
         m.data->'join_bundle_selection'->>'rule'                  as rule,
         m.data->'join_evidence'->>'reason'                        as failure,
         (select min((t->>'timestamp')::timestamptz at time zone 'UTC')
            from jsonb_array_elements(m.data->'status_transition') t
           where t->>'to' = 'active')                              as active_at
    from meetings m
   where m.platform = 'google_meet' and m.created_at > now() - interval '7 days'
)
select ran, rule, fallback, count(*) as runs, count(active_at) as admitted,
       round(100.0 * count(active_at) / count(*), 1) as admitted_pct,
       percentile_cont(0.5) within group (order by extract(epoch from active_at - created_at)) as p50_s_to_active
  from runs group by 1, 2, 3 order by runs desc;
```

Group by `failure` instead of `fallback` for the failure reasons per version.

**When the surface changes.** A bundle must keep the exports the bot's join driver calls
(`REQUIRED_EXPORTS` in `services/bot/src/join-module.ts`) and their meaning. A change to any of them
raises `JOIN_API_VERSION` in `src/index.ts`; bots built before it refuse the new bundle
(`interface_mismatch`) and keep running their own join until their image is rebuilt.
