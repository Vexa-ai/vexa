# CloakBrowser Bot Overlay — Diagnostic & Maintenance Guide

> Written for fast diagnosis and repair by both humans and local/open-weight agent harnesses (e.g., Hermes).

This directory contains the overlay files used by `core/meetings/services/bot/Dockerfile.cloak` to build `vexa/vexa-bot:cloak` on top of `vexa/vexa-bot:dev`, swapping Playwright's bundled Chromium with a local Linux CloakBrowser binary.

---

## 1. File Map (Single Source of Truth)

| File | Responsibility |
| --- | --- |
| `core/meetings/services/bot/Dockerfile.cloak` | Derived image `FROM vexa/vexa-bot:dev`; unpacks CloakBrowser tarball, runs `patch-playwright-bindings.mjs`, replaces Playwright's `chrome` with `chrome-wrapper.sh`. |
| `core/meetings/services/bot/cloakbrowser/patch-playwright-bindings.mjs` | Version-agnostic patch for `playwright-core` (`crPage.js` + `page.js`) so `Runtime.addBinding` (`__playwright__binding__`) survives Chromium 158+ `RenderDocument` navigations. |
| `core/meetings/services/bot/cloakbrowser/chrome-wrapper.sh` | Installed at Playwright's `chromium.executablePath()`. Ensures `$HOME/.cloakbrowser` exists, strips `--enable-unsafe-swiftshader` and `--incognito`, adds `--fingerprint=<seed>`, and `exec`s `/opt/cloakbrowser/chrome`. |
| `core/runtime/src/runtime_kernel/profiles.py` | `meeting-bot` `Runnable` sets `forward_env=("CLOAKBROWSER_LICENSE_KEY",)`. |
| `core/meetings/modules/remote-browser/src/sandbox.ts` | `BROWSER_ENV_KEYS` includes `'CLOAKBROWSER_LICENSE_KEY'` so `browserEnv()` does not strip it before spawning Chromium. |
| `deploy/compose/docker-compose.yml` | Passes `CLOAKBROWSER_LICENSE_KEY` to `runtime` and defines build-only service `bot-cloak` under `profiles: ["cloak"]`. |
| `Makefile` & `deploy/compose/Makefile` | `make bot-cloak` builds `vexa/vexa-bot:cloak` via Compose's `cloak` profile. |

---

## 2. Build & Run Commands

```bash
# 1. Build base bot image (only needed when Vexa bot TypeScript changes)
make bot

# 2. Build CloakBrowser bot image (expects cloakbrowser-linux-<arch>.tar.gz at repo root)
make bot-cloak
# Equivalent Compose command:
# docker compose -p vexa-v012 -f deploy/compose/docker-compose.yml --profile cloak build bot-cloak
```

Required in `deploy/compose/.env`:
```dotenv
BROWSER_IMAGE=vexa/vexa-bot:cloak
CLOAKBROWSER_LICENSE_KEY=cb_...
```

Apply `.env` or `runtime` changes:
```bash
IMAGE_TAG=dev docker compose -p vexa-v012 -f deploy/compose/docker-compose.yml up -d --no-build --force-recreate runtime
```

---

## 3. Fast Triage Table (Symptom → Root Cause → Exact Fix)

| Symptom / Error | Root Cause | Exact Fix |
| --- | --- | --- |
| `process did exit: exitCode=76` | CloakBrowser concurrent session limit reached (free plan = 1 seat). | Stop any running `vexa-mtg-*` container (`docker stop <name>`). If force-killed, wait ~4 min for server lease expiry. |
| `process did exit: exitCode=77` | `CLOAKBROWSER_LICENSE_KEY` missing, invalid, or stripped before reaching Chromium. | 1) Confirm `CLOAKBROWSER_LICENSE_KEY` is in `deploy/compose/.env`. 2) Confirm `runtime` has it (`docker inspect vexa-v012-runtime-1`). 3) Confirm `profiles.py` has `forward_env=("CLOAKBROWSER_LICENSE_KEY",)` and `sandbox.ts` has `'CLOAKBROWSER_LICENSE_KEY'` in `BROWSER_ENV_KEYS`. |
| `process did exit: exitCode=78` | Container cannot reach `cloakbrowser.dev` for license check. | Check outbound internet/DNS/proxy inside the `vexa-v012_bots` Docker network. |
| `process did exit: exitCode=79` | `$HOME/.cloakbrowser` is not writable. | Bot runs as `USER 10002:10002` with `HOME=/tmp`; confirm `chrome-wrapper.sh` runs `mkdir -p "${HOME:-/tmp}/.cloakbrowser"`. |
| `capture bridge: page-side start failed: Error: page.evaluate: TypeError: this._global[this._globalBindingName] is not a function` | `Runtime.addBinding` (`__playwright__binding__`) was lost on cross-origin navigation (`RenderDocument`). | Re-check `patch-playwright-bindings.mjs` ran during `make bot-cloak`. Run Smoke Test B below to verify. |
| Build fails in `patch-playwright-bindings.mjs`: `Could not locate ...` | Playwright was upgraded and renamed/reformatted `_onExecutionContextCreated` or `exposePlaywrightBindingIfNeeded`. | Inspect the two files printed in the error (`lib/server/chromium/crPage.js` and `lib/server/page.js` inside `vexa/vexa-bot:dev`), check if Playwright now re-sends `Runtime.addBinding` natively (test with Smoke Test B), or update the regex in `patch-playwright-bindings.mjs`. |
| Bot joins Teams as guest `"Vexa"` instead of authenticated user | `--incognito` was passed to Chromium (from `getJoinBrowserArgs()`) OR `POST /bots` API key belongs to a different user than the saved bot account. | 1) Verify `chrome-wrapper.sh` strips `--incognito`. 2) Verify `GET /bot-accounts` with the same `X-API-Key` returns an account with `"state": "ok"`. |
| `docker run vexa/vexa-bot:cloak <cmd>` prints `VEXA_BOT_CONFIG env is missing` | `ENTRYPOINT ["/app/entrypoint.sh"]` ignores CMD args. | Always pass `--entrypoint ""` for ad-hoc `docker run` commands. |
| `[remote-browser] Chromium runs without its sandbox: this host refuses it an unprivileged user namespace` | Plain `docker run` uses Docker's default seccomp profile (blocks `CLONE_NEWUSER`). | Harmless in ad-hoc tests; when spawned by Vexa `runtime`, Vexa attaches its custom seccomp profile so Chromium runs sandboxed. |
| `HeadlessChrome/141...` appears in test output | `headless: true` launches Playwright's separate `chromium_headless_shell`, not `chrome`. | Always test with `headless: false` on Xvfb (`DISPLAY=:99`), which matches Vexa's real runtime path. |
| Teams/WebGL OS mismatch | Passing `--fingerprint-platform=windows` conflicts with `remote-browser/src/browser.ts`'s `addInitScript` Linux Mesa WebGL spoof. | Do NOT add `--fingerprint-platform=windows` in `chrome-wrapper.sh` unless you also disable the Mesa WebGL spoof in `browser.ts`. |

---

## 4. One-Command Verification Suite

### Smoke Test A — Shared libraries & binary version
```bash
docker run --rm --entrypoint "" vexa/vexa-bot:cloak sh -c '
  ldd /opt/cloakbrowser/chrome | grep "not found" || echo "All libs OK"
  /opt/cloakbrowser/chrome --version
'
```
Expected: `All libs OK` and `CloakBrowser 158...`.

### Smoke Test B — Native env forwarding + cross-origin `exposeFunction` (proves capture bridge works)
> Always wrap in `try { ... } finally { await context.close(); }` so the CloakBrowser license seat is released immediately.
```bash
docker run --rm --entrypoint "" \
  -e CLOAKBROWSER_LICENSE_KEY="$(tr -d '[:space:]' < cb_lic.txt)" \
  vexa/vexa-bot:cloak bash -c '
Xvfb :99 -screen 0 1920x1080x24 >/tmp/xvfb.log 2>&1 &
sleep 1
DISPLAY=:99 node -e "
const { launchPersistentBrowser, getAuthenticatedBrowserArgs } = require(\"/app/core/meetings/modules/remote-browser/dist/index.js\");
(async () => {
  const { context, page } = await launchPersistentBrowser({
    dataDir: \"/tmp/test-profile\",
    args: [...getAuthenticatedBrowserArgs(), \"--site-per-process\"],
    headless: false,
  });
  try {
    await context.exposeFunction(\"logBot\", (m) => console.log(\"logBot:\", m));
    await page.goto(\"https://example.com\", { waitUntil: \"domcontentloaded\" });
    await page.exposeFunction(\"testFn\", (x) => \"ok:\" + x);
    console.log(\"UA:\", await page.evaluate(() => navigator.userAgent));
    console.log(\"webdriver:\", await page.evaluate(() => navigator.webdriver));
    await page.evaluate(() => globalThis.logBot(\"ok\"));
    console.log(\"testFn:\", await page.evaluate(() => globalThis.testFn(1)));
  } finally {
    await context.close();
  }
})().catch(e => { console.error(e); process.exit(1); });
"
'
```
Expected: `UA: ... Chrome/158...`, `webdriver: false`, `logBot: ok`, `testFn: ok:1`.

### Smoke Test C — Runtime env forwarding check
```bash
docker run --rm --entrypoint "" vexaai/vexa-runtime:dev python -c '
import os, sys
sys.path.insert(0, "/app/src")
os.environ["BROWSER_IMAGE"] = "vexa/vexa-bot:cloak"
os.environ["CLOAKBROWSER_LICENSE_KEY"] = "cb_test"
from runtime_kernel.profiles import default_registry
r = default_registry().resolve("meeting-bot")
assert "CLOAKBROWSER_LICENSE_KEY" in r.forward_env, r.forward_env
print("OK:", r.forward_env)
'
```

---

## 5. Upgrading Playwright or CloakBrowser

1. **Upgrading CloakBrowser binary:**
   - Replace `cloakbrowser-linux-arm64.tar.gz` (or pass `CLOAKBROWSER_TARBALL=cloakbrowser-linux-x64.tar.gz` on x86_64) at the repo root.
   - Run `make bot-cloak`, then Smoke Test A and Smoke Test B.
2. **Upgrading Playwright in Vexa:**
   - Rebuild base bot (`make bot`), then run `make bot-cloak`.
   - `patch-playwright-bindings.mjs` resolves `playwright-core` dynamically (no hardcoded version).
   - If the patch script throws `Could not locate ...`:
     1. First test whether the newer Playwright fixed Chromium 158+ `RenderDocument` bindings natively (build without the patch and run Smoke Test B).
     2. If `testFn` still fails with `this._global[this._globalBindingName] is not a function`, inspect `crPage.js` (`_onExecutionContextCreated`) and `page.js` (`exposeBinding`) inside `vexa/vexa-bot:dev` and update the two regexes in `patch-playwright-bindings.mjs`.
