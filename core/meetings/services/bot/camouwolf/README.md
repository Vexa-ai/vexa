# Camouwolf Meeting Bot Overlay (`vexa/vexa-bot:camouwolf`)

Open-source C++-patched Chromium overlay for `@vexa/bot` using [CamouBrowser/camouwolf](https://github.com/CamouBrowser/camouwolf) — **no license key and unlimited concurrent sessions**.

## Build & Select

```bash
# 1. Build base bot (only when Vexa bot source changes)
make bot

# 2. Build Camouwolf overlay (uses browser_binaries/camouwolf-<ver>-lin.<arch>.zip if present,
#    otherwise auto-downloads matching linux arm64/amd64 release + verifies SHA-256)
make bot-camouwolf
```

To use a pre-downloaded local archive (skipping the GitHub download), place it at:
- `vexa/browser_binaries/camouwolf-158.0.8127.36-alpha.2-lin.arm64.zip` (or `.x86_64.zip` on amd64), or pass `CAMOUWOLF_ARCHIVE=browser_binaries/<filename>`.

In `deploy/compose/.env`:
```env
BROWSER_IMAGE=vexa/vexa-bot:camouwolf
```

Then recreate `runtime` so it picks up the new `BROWSER_IMAGE`:
```bash
IMAGE_TAG=dev docker compose -p vexa-v012 -f deploy/compose/docker-compose.yml up -d --no-build --force-recreate runtime
```

## How Pluggable Browser Selection Works

Both `Dockerfile.camouwolf` and `Dockerfile.cloak` use Vexa's pluggable browser contract in `@vexa/remote-browser`:

| Env Var | Default | Purpose |
| --- | --- | --- |
| `VEXA_BROWSER_EXECUTABLE_PATH` | *(bundled Playwright Chromium)* | Path to any Chromium-compatible binary or wrapper script |
| `VEXA_BROWSER_STEALTH_MODE` | `js` | `js` (playwright-extra + JS WebGL spoof), `native` (raw Playwright, lets C++ browser own fingerprints), or `none` |
| `VEXA_BROWSER_ENV_ALLOW` | *(empty)* | Comma-separated extra env var names to pass through `browserEnv()` (never allows `VEXA_BOT_CONFIG`, `NODE_OPTIONS`, `LD_PRELOAD`) |
| `CAMOU_CONFIG_1..N` | *(default Linux desktop profile in wrapper)* | Optional custom Camouwolf JSON fingerprint config; automatically forwarded through `browserEnv()` |

## Smoke Test

```bash
docker run --rm --entrypoint "" vexa/vexa-bot:camouwolf \
  /opt/camouwolf/camouwolf --version
```
