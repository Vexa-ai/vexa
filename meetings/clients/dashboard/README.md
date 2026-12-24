# Dashboard

The web pages of meetings: send a bot, record a room with a phone, read a transcript live or later, play a recording, manage keys and the webhook.

Compose, Helm and Lite all ship it.

## Why it exists

The product answers calls and has no page. A person who writes no code needs one to send a bot and read what was said, and
one to have a conversation in a room written down, where there is no call to send a bot to.

## How it works

1. A page in `src/app/` draws itself from `src/components/`, and keeps what it knows in `src/stores/`.
2. It calls the app's own `/api/*` routes. Each forwards to the Gateway with the person's token, which lies in a cookie.
3. `/ws`, live updates, goes to the Gateway without a route. So do the live view of a bot account's sign-in browser,
   `/bot-accounts/sessions/<id>/vnc`, and the sound of a room, `/voice-notes/<id>/stream`: `src/proxy.ts` adds the person's
   key to them, since a page cannot, and only for a page of this dashboard. A proxy in front must set `X-Forwarded-Host` itself, never pass on a caller's.
4. `src/proxy.ts` runs before every request, routes and the rewrite included, and lets none through without the session
   it needs.

### Sessions

`src/lib/access.ts` says what each path needs, and a path it does not name needs a session.

| Path | Needs |
|---|---|
| the sign-in routes, `/api/config`, `/api/health` | nothing; each is listed with its reason |
| any other `/api/*`, `/ws` | a signed-in person |
| the live view's socket, the socket of a room's sound | a signed-in person, and a page of this dashboard (its `Origin`) |
| `/api/admin/*` | an open admin session |
| pages and static files | nothing: a page holds no data until a route gives it some |

- No session is `401`. When the Gateway cannot say whose token it is, the answer is `503`, never a pass.
- There is no setting that turns sign-in off. For a machine nobody else reaches, `VEXA_ALLOW_DIRECT_LOGIN=true` signs an
  email in at once, unverified.
- A token the Gateway accepted is not asked about again for 10 seconds, so a revoked key can work that long.
- Uptime checks use `/api/health`; `/api/version` needs a session.
- Connecting Zoom or Google Calendar can be finished only by the person who started it.
- Each cookie has its own signing secret: `NEXTAUTH_SECRET` for Google and Microsoft sign-in, `JWT_SECRET` for emailed links
  and the admin session, at least 32 bytes long. The key to Identity signs nothing.
- An emailed link (`src/lib/sign-in-link`) works once, for 15 minutes, in the browser that asked for it. Identity keeps the record of
  used links and counts the requests, so several replicas act as one. A browser that signed in with one before keeps a cookie that
  gives it its own count (`rate-limit.ts`).

### Recording a room

`/room` records with the microphone of the phone or computer it is open on, as a [voice note](../../../shared/docs/docs/how-to/voice-notes.mdx),
so the sound takes the way every meeting's sound takes. `src/lib/room/` does it:

| File | Does |
|---|---|
| `microphone.ts` | the browser's microphone, as chunks with the time each was heard |
| `framer.ts` | frames of 100 ms, and the times in which nothing was heard |
| `sender.ts` | keeps each frame until Vexa has it, connects again, starts the next note before the limit of one |
| `recorder.ts` | one recording per tab, and what the page shows of it |

- A phone stops a page's microphone for a call, another app or a locked screen, often without a word. The page then says
  that it hears nothing, asks for the microphone again when it is in front, and lists the times it missed.
- Sound that is not sent yet is only in the page's memory, at most 30 minutes of it, and never on the device's disk. When the
  browser closes the page it is gone; the page says so the next time.
- A long recording is several meetings, one after the other. A new part never starts after someone stopped the running one.
- Vexa may fail to write down sound that arrived. While recording, the page says when it hears sound and no text comes; for a
  part that ended it lists the times that are missing (`include_gaps` of the transcript).
- Vexa answers a ping after it took all that was sent before it: that answer confirms the sound, about once a second.
- That Vexa took the sound does not mean that its bot read it. A part counts as written once its note ended by this page's
  Stop. When it ended in another way that no person asked for, a restart of the bot's server too, the sound after its last text is sent again as a part of its own; for that the page
  keeps the last ten minutes also after they were sent. A few seconds may then be written down twice.
- When the last seconds of a part were not confirmed, or were loud and have no text, the page says how many.
- After 5 minutes without the microphone or 15 without speech the recording pauses, and goes on only when someone presses
  Resume: other people may be in the room by then.
- **Someone said no** ends the recording for everybody, throws away what was not sent, and offers to delete the rest.
  Sound that Vexa already had may still be written down until it is deleted.
- On every other page, the sign-in pages too, a bar says that the device records. When a page breaks, the recording pauses.
  Signing out closes the microphone and forgets what was not sent.
- Browsers give the microphone only to a page served over HTTPS, or on `localhost`.

## The tree

```
dashboard/
├── README.md
├── .env.example              every setting, one line each
├── next.config.ts            path prefix, the two rewrites, the redirect of /docs to the documentation site
├── Dockerfile, docker-entrypoint.sh, Makefile     the image and how it is made
├── components.json           settings of shadcn/ui, from which most files in src/components/ui were taken
├── config.v1.json            the declaration of every setting the dashboard reads
├── public/icons/             the Vexa logo, vexadark for a light page and the site's icon, vexalight for a dark page;
│                             the Cursor and VS Code icons of the page that connects an assistant
├── scripts/                  write the release label the pages show, and check that the image holds it
├── src/
│   ├── proxy.ts              the session check before every request
│   ├── app/                  one file per page and per route; its folders are the addresses
│   │   ├── favicon.ico       the dashboard's icon in a browser tab
│   │   └── api/              the routes: forward to the Gateway, to Identity; sign-in; webhooks
│   ├── components/           what pages are drawn from, one folder per area; ui/ holds the plain controls
│   ├── hooks/                live updates, the runtime settings, a link kept through sign-in
│   ├── stores/               what a page knows: who is signed in, the meetings, the open meeting
│   ├── lib/                  sessions, calls to the services, and small pure helpers
│   └── types/                meeting, transcript and recording as the Gateway sends them
└── tests/                    the tests; session-guard.test.ts holds every route to the table above
```

## Doors and seams

| Direction | The other side | By which contract |
|---|---|---|
| in | a person's browser | the pages and `/api/*` |
| out | the Gateway | `api.v1`; `ws.v1` on the live socket |
| out | Identity, with the operator's key: people, their keys, their webhook | Identity's admin routes |
| out | a language model, when `AI_MODEL` is set | the provider's |

The call to Identity is the one place where a client goes past the Gateway.

## What it does not do

- It keeps no data. Everything it shows it asked for.
- It decides no rights: the Gateway and Identity do.

## Run and check it alone

From this folder, with the settings of `.env.example` in `.env.local`:

```
npm run dev       # http://localhost:3001
npm test
```

## Run the image

```bash
docker run --rm -p 3000:3000 \
  -e VEXA_API_URL=http://your-vexa-host:8056 \
  -e VEXA_ADMIN_API_URL=http://your-admin-api-host:8001 \
  -e VEXA_ADMIN_API_KEY="$ADMIN_API_TOKEN" \
  -e NEXTAUTH_SECRET="$(openssl rand -hex 32)" \
  -e JWT_SECRET="$(openssl rand -hex 32)" \
  vexaai/dashboard:latest
```

> **Production:** Use immutable tags (e.g., `0.10.0-260405-0108`) instead of `:latest` for reproducible deployments.

Then open `http://localhost:3000`. (The container listens on port 3000; the `npm run dev` server uses port 3001.)

## URL Proxy Pattern

All gateway requests from the browser go through Next.js server-side proxies — never directly to the gateway URL. This avoids CORS issues and keeps the gateway URL as a single env var (`VEXA_API_URL`).

| Browser path | Proxied to | Configured in |
|---|---|---|
| `/api/vexa/*` | `${VEXA_API_URL}/*` | `src/app/api/vexa/[...path]/route.ts` |
| `/ws` | `${VEXA_API_URL}/ws` | `next.config.ts` rewrites |
| `/bot-accounts/sessions/<id>/vnc`, `/voice-notes/<id>/stream` | the same path of `${VEXA_API_URL}`, with the session's key | `src/proxy.ts` |

**Rule:** Components must use relative paths (`/api/vexa/meetings`) for fetch calls. The public gateway URL (`publicApiUrl` from `/api/config`) is only for display.

In Docker Compose, `VEXA_API_URL` comes from the root `.env`. In Kubernetes, it comes from a ConfigMap.

## Recording Playback (Post-Meeting)

On completed meetings, the meeting detail page can show an audio playback strip (if a recording exists) and highlight transcript segments during playback. Clicking a segment seeks the audio.

Backend requirements:
- Vexa must expose recordings in the transcript response (so the dashboard can discover recordings without extra calls).
- `GET /recordings/{recording_id}/media/{media_file_id}/raw` should stream audio with `Range` support (`206`) and `Content-Disposition: inline` so browser seeking works.

Notes:
- The dashboard fetches audio through its own `/api/vexa/...` proxy to avoid MinIO/S3 CORS issues.

## Zoom Notes

Zoom meeting joins require additional setup in the Vexa backend (Zoom Meeting SDK + OAuth/OBF). See [Zoom SDK deployment](https://docs.vexa.ai/deployment-zoom-sdk).

## Required Configuration

| Variable | Required | Notes |
|---|---|---|
| `VEXA_API_URL` | Yes | Vexa API base URL (usually `http://localhost:8056` for local Vexa) |
| `VEXA_ADMIN_API_KEY` | Yes | Admin API key used for auth/user management |
| `VEXA_ADMIN_API_URL` | Yes | Identity's address (admin-api), as the dashboard's server reaches it |
| `NEXTAUTH_SECRET` | Yes | At least 32 bytes: `openssl rand -hex 32` |

The dashboard checks these at its start (`src/lib/settings-check.ts`), with `JWT_SECRET`, `SMTP_PORT` and the mail login when they are
set. A wrong one stops it, and its log names every one of them.

## Common Optional Configuration

| Area | Variables |
|---|---|
| Session/auth | `NEXTAUTH_URL`, `JWT_SECRET`, `NEXT_PUBLIC_APP_URL` |
| Cookie names (default `vexa-token`, `vexa-user-info`) | `VEXA_AUTH_COOKIE_NAME`, `VEXA_USER_INFO_COOKIE_NAME` |
| Magic-link email | `SMTP_HOST` turns it on; `SMTP_USER` with `SMTP_PASS`, or neither for a relay without a login, which then needs `SMTP_FROM`; `SMTP_PORT` (587 with a login, 25 without), `SMTP_SECURE`. Sign-in mail needs the dashboard's public address: `NEXTAUTH_URL` |
| Google OAuth | `ENABLE_GOOGLE_AUTH`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`; for the calendar `GOOGLE_OAUTH_STATE_SECRET` |
| Zoom OAuth | `ZOOM_OAUTH_CLIENT_ID`, `ZOOM_OAUTH_CLIENT_SECRET`, `ZOOM_OAUTH_REDIRECT_URI`, `ZOOM_OAUTH_STATE_SECRET` |
| Features | `VEXA_FEATURES`, the deployment's own value: `browser_bots` shows the page of bot accounts; `recording_transcribe` with `recording_retranscribe` shows "transcribe again" |
| AI assistant | `AI_MODEL`, `AI_API_KEY`, `AI_BASE_URL` |
| Registration policy | `ALLOW_REGISTRATIONS`, `ALLOWED_EMAIL_DOMAINS` |
| Bot defaults | `DEFAULT_BOT_NAME` |
| Hosted mode | `NEXT_PUBLIC_HOSTED_MODE` |
| Frontend/public URLs | `NEXT_PUBLIC_APP_URL`, `NEXT_PUBLIC_BASE_URL`, `NEXT_PUBLIC_WEBAPP_URL` |

See `.env.example` for a complete template.

## Troubleshooting

- Login or admin routes fail: verify `VEXA_ADMIN_API_KEY` is valid.
- Dashboard loads but data is empty: verify `VEXA_API_URL` is reachable from the container/runtime.
- OAuth callbacks fail: verify `NEXTAUTH_URL` and provider redirect URIs match exactly.
- Transcript page shows no data: verify the user's token has the `bot` or the `tx` scope. Either one can send bots and read transcripts; a token with neither gets 403 on `/transcripts` endpoints.
- Browser session creation fails: verify the token has `browser` scope and concurrent bot limit is not exceeded (error: "Concurrent bot limit reached (N/5)").
- POST /bots returns 422 `[object Object]`: the gateway requires `platform` + `native_meeting_id` fields. The dashboard client-side parses meeting URLs to extract these. If the URL parse fails, the raw URL is sent and the gateway rejects it.
