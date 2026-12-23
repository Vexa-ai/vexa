# meetings/shared/deploy/lite/bin — lite container helper scripts

In-image scripts for the single-container [lite](../README.md) deployment. Copied to
`/usr/local/bin` (or invoked by supervisord) inside `vexa-lite:dev`.

| Script | Role |
|---|---|
| `vexa-bot-launch` | meeting-bot launcher the runtime execs per meeting via the **process backend** (`BOT_COMMAND`). Starts the bot's own X display (an Xvfb as the bot's uid, on a number it picks, with a cookie only this bot holds, its sockets checked to be that Xvfb's before the bot runs) and its own PulseAudio daemon (its `tts_sink → virtual_mic` graph, in its private HOME), then runs the bot worker. |
| `vexa-runtime` | supervisord's runtime launcher: starts the runtime from a cleared environment — the keys its config.v1 declaration names plus host plumbing — so no service secret of the instance reaches the runtime or any bot or worker it spawns. |
| `vexa-agent-worker` | agent-worker launcher the runtime execs per dispatch (`AGENT_WORKER_COMMAND`) — the claude-in-process turn under the agent venv. |
| `bot-display` | the bot launcher's: `cookie` writes a fresh X authority file (0600, in the bot's HOME) for the bot's own display; `check` refuses to go on unless both of the display's sockets (abstract and `/tmp/.X11-unix/X<n>`) are answered by the bot's own Xvfb. |
| `no-user-namespaces` | supervisord's, for every service but the runtime: sets `no_new_privs`, installs the runtime's user-namespace refusal (`meetings/runtime/src/runtime_kernel/userns.py`, loaded from its file) and execs the service. The container's seccomp profile (`meetings/runtime/src/runtime_kernel/seccomp-userns.json`) allows user namespaces for the meeting bots' Chromium sandbox; no service keeps that. |
| `render-supervisord` | the entrypoint writes the supervisor config Lite runs through it: the template names the runtime caller credential as `@RUNTIME_API_TOKEN@` in the `environment=` lines of the runtime and its two callers, and this writes a root-only (0600) copy with the value, read from stdin, in place. The credential is never exported, so no other program inherits it; a value shorter than 32 bytes or outside URL-safe characters is refused. |
| `persisted-secret` | prints the secret kept in a file, minting and saving one (0600) on first use — the entrypoint's source for `NEXTAUTH_SECRET` and `VEXA_DISPATCH_SIGNING_KEY` when none is given, under `$VEXA_LITE_STATE_DIR` (default `/var/lib/vexa/state`). |
| `zero-login-warning` | the entrypoint's, on the rendered supervisor config: prints a banner on stderr (the container log) when `VEXA_TERMINAL_ZERO_LOGIN` is on and the terminal listens beyond loopback — who can then act as the instance's user, and the two fixes. Never stops the container. |
| `provision-key.sh` | background (from the entrypoint): mints a self-host API key once admin-api is up and hands it to the dashboard + terminal (the key zero-login acts as, when it is opted into). With zero-login off, the default, it then prints a one-time sign-in link for `self-host@vexa.ai` to the container log. No-op if `VEXA_API_KEY` is supplied. |
| `vexa-signin-link` | the operator's, by `docker exec`: prints a one-time sign-in link (default `self-host@vexa.ai`, or the address given) with the terminal's own minting rule (`clients/terminal/scripts/signin-link.mjs`) and link key. Works once, for an hour. |
