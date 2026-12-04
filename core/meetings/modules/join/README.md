# @vexa/join — the isolated meeting-joining layer

_meetings/ · module (brick) · Google Meet + MS Teams + Zoom **web client** + Jitsi Meet + Nextcloud Talk._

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
