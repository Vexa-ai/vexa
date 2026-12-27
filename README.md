<div align="center">

<img src="shared/docs/assets/logodark.svg" alt="Vexa logo" width="72"/>

# Vexa

**Open-source meeting bots and real-time transcription — cloud or fully self-hosted.**

A bot joins your Google Meet, Microsoft Teams, and Zoom calls and streams speaker-attributed
transcripts in real time — through our API or one *you* host. Apache-2.0. (Zoom: the bot's sound and
transcript are not yet shown with this release. Jitsi: transcripts
seen with synthetic speakers, not yet with real participants — [#883](https://github.com/Vexa-ai/vexa/issues/883).)

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-1.0-informational.svg)](#️-status--roadmap)
[![Deploy](https://img.shields.io/badge/deploy-cloud%20or%20self--hosted-success.svg)](#-quickstart)
[![Discord](https://img.shields.io/badge/chat-Discord-5865F2.svg)](https://discord.gg/Ga9duGkVz9)

**[vexa.ai](https://vexa.ai)** runs Vexa as a hosted service.

</div>

---

**[Connect your agent](https://vexa.ai/connect?utm_source=github&utm_medium=readme)**
· **[Get an API key](https://vexa.ai/start?utm_source=github&utm_medium=readme)**
· **[Talk to the founder](https://cal.com/dmitrygrankin/web)**

## Why Vexa

Run the stack yourself, point it at your own transcription service, and own what your meetings
produce. Run the speech service yourself and your sound goes to no one but the meeting platform, unless
you or your people send it elsewhere ([what leaves the install](https://docs.vexa.ai/review/what-is-stored#what-leaves-the-install)). With
a token from vexa.ai, the quicker way to try it, the sound goes to
our hosted speech service, which uses Cloudflare Workers AI.
`TRANSCRIPTION_SERVICE_URL` decides which; it is empty until you set it.

1. **Vexa is *in* the meeting.** A real bot joins Meet, Teams and Zoom — Zoom's sound and transcript not yet
   shown with this release, Jitsi tried live with synthetic speakers only — and streams speaker-attributed transcripts live. That bot fleet is the
   genuinely hard part — a "chat with your docs" tool starts *after* a transcript exists. Vexa
   produces it.

2. **Your meetings stay yours.** Transcripts are rows in your own Postgres and recordings are plain
   files in your own object storage.

3. **Your agent plugs in.** An MCP endpoint and a REST API give the agent you already use the
   meeting tools: send a bot, read the transcript, list the recordings.

---

## ⚡ Quickstart

**Just want a bot in a meeting?** Use the hosted service — no install. Sign in at
[vexa.ai/signin](https://vexa.ai/signin), copy your key from [your account page](https://vexa.ai/account),
and send a bot:

```bash
curl -X POST "https://api.cloud.vexa.ai/bots" \
  -H "X-API-Key: $API_KEY" -H "Content-Type: application/json" \
  -d '{"platform":"google_meet","native_meeting_id":"abc-defg-hij","bot_name":"Vexa"}'
```

More calls: [Send a bot](https://docs.vexa.ai/how-to/send-a-bot).

### Or self-host the whole stack

Self-host on one host, then explore it in the dashboard or drive it over the API.
Linux (Ubuntu 24.04) is the production target; a Mac with Docker Desktop works fine for a local
evaluation — everything runs in containers either way.

**Prerequisites** — `make`, **Docker engine ≥ v26** (`make all` checks), and transcription: a free token at
[vexa.ai/account](https://vexa.ai/account), or your own transcription unit
(`meetings/transcription/deploy`, on a GPU or a CPU). With our token the meeting's sound goes to
our hosted speech service, which uses Cloudflare Workers AI; with your own unit it
does not. By default `POST /bots` **requires** STT and answers **503** when it is missing
(`make all` warns when the credentials block in `.env` is empty). Capture-only is an explicit opt-out:
`{"transcribe_enabled": false}` on the spawn (or set `TRANSCRIBE_ENABLED=false` for the deployment).

> **Build machine:** `make all` **pulls** the published, release-validated images — no build, so a
> modest box is fine. `make lite` (the single-container all-in-one image) is lighter still. Building
> from this checkout instead (`make dev`, for contributors) wants **8 vCPUs and 16 GB RAM**.

```bash
git clone https://github.com/Vexa-ai/vexa.git && cd vexa
make all      # full Docker Compose stack — seeds .env, pulls the images (bot included),
              # prints your API key + URLs. Contributors: `make dev` builds from this checkout.
```

When `make all` finishes it prints your key and URLs:

```text
  Dashboard   : http://localhost:13000     # the web client
  API gateway : http://localhost:18056     # the API
  API key     : vxa_…
```

**Before a real meeting, know what is kept.** Next to transcripts and recordings, bots keep a raw copy of the
sound, captions and speaker events in your object storage, so that a problem can be replayed. It is on by default here and in Lite, **also when recording is
off**, and off by default in the Helm chart. To stop it, set `VEXA_CAPTURE_SIGNAL_DEFAULT=false` in `meetings/shared/deploy/compose/.env` and run `make all` again: new bots keep none, and
copies already made stay until you delete the meeting or the copies pass their size limit (`SIGNAL_TAPE_BUDGET_BYTES`, 50 GiB). [What is stored](https://docs.vexa.ai/security-compliance#what-is-stored-and-by-what-default).

**The bot's browser hides that it is automated.** By default (`BOT_HIDE_AUTOMATION` unset) it hides
`navigator.webdriver` and other signs of automation from the meeting page, and reports an Intel graphics card
instead of its software renderer. The bot still joins under the name you give it. Set `BOT_HIDE_AUTOMATION=false`
for the deployment to launch a plain browser; Google Meet may then refuse more guest bots. [Configuration](https://docs.vexa.ai/configuration).

### Explore in the dashboard (the fast path)

Open **`http://localhost:13000`** and sign in with a link from
`make -C meetings/shared/deploy/compose signin-link EMAIL=you@example.com`. There you can, with no curl:

- **Send a bot** — paste a Meet / Zoom / Teams / Jitsi URL; a bot joins as a participant.
- **Watch the transcript** stream in live, speaker-attributed, draft-then-confirmed.
- **Play recordings, make API keys, set webhooks and connect a calendar.**

### Or drive it over the API

```bash
export API_KEY=vxa_...
export API_BASE=http://localhost:18056

# send a bot into a live call, then read the transcript as it streams
curl -X POST "$API_BASE/bots" \
  -H "X-API-Key: $API_KEY" -H "Content-Type: application/json" \
  -d '{"platform":"google_meet","native_meeting_id":"abc-defg-hij","bot_name":"Vexa"}'

curl -H "X-API-Key: $API_KEY" "$API_BASE/transcripts/google_meet/abc-defg-hij"
```

`platform` is `google_meet` · `teams` · `zoom` · `jitsi`; `native_meeting_id` is the code from the join URL.

---

## 🧩 How it works

One **gateway** is the front door: it checks your key and routes each request. **meeting-api** owns
bots, transcripts, recordings and planned meetings. The **runtime** starts every bot in its own
isolated, short-lived container and reaps it when the call ends. The parts talk to each other inside your network; the bot reaches the meeting platform and
the speech service you set.

The same `runtime.v1` lifecycle runs on any of three backends:

| Backend (`RUNTIME_BACKEND`) | A bot is… | State |
|---|---|---|
| **`docker`** (default) | its own container via the Docker socket — brought up with `make all` | ✅ Shipped (open core) |
| **`process`** | a child process, no Docker socket required | ✅ Available |
| **`k8s`** | a bare **Pod**, scheduled across a cluster | ✅ Available; Helm chart in `meetings/shared/deploy/helm` |

Same control plane, same bot — only how the container is created changes. The modules and the
contracts between them are in [Modules & Seams](https://docs.vexa.ai/architecture/modules).

---

## 🚀 Deployment options

Two ways to run Vexa, one codebase:

**1. Personal / dev — Docker on your Mac, Linux, or Windows machine.**
Single container (`make lite` — the all-in-one Vexa Lite image) or the full Compose stack
(`make all`). You get the full service: bots, transcripts, recordings and the dashboard.

**2. Cloud — Helm on Kubernetes / OpenShift.**
The chart in [`meetings/shared/deploy/helm`](https://github.com/Vexa-ai/vexa/tree/v1.0.2/meetings/shared/deploy/helm) deploys the same control plane with
`RUNTIME_BACKEND=k8s`: **every bot is its own Kubernetes workload** (a bare Pod), so capacity is your
cluster's scheduler, not a bigger box — multi-tenant and multiuser from the start. K8s backend status is
tracked honestly in [Status](#️-status--roadmap).

---

## 🏠 Deploy & configure

`make all` brings up the full stack via Docker Compose on one Linux host — each service in its own
container, bound to loopback:

| Service | Role |
|---|---|
| **gateway** `:18056` | the one front door — auth, scopes, routing |
| **dashboard** `:13000` | the web client |
| **meeting-api** | bots, transcripts, recordings |
| **runtime** | spawns bot containers on demand |
| **admin-api** · redis · postgres · **storage** | keys · bus + scheduler · metadata · recordings (versitygw: plain files in a local volume) |

- **Runtime backend** — `RUNTIME_BACKEND=docker` (default) or `k8s` (a Pod per bot).
- **Transcription is a separate GPU unit** — `make all` runs **GPU-free**; stand up the STT service
  (faster-whisper, OpenAI-compatible) from `meetings/transcription/deploy` on any GPU box and point `.env` at it.
  Or use a free hosted token at [vexa.ai/account](https://vexa.ai/account) while testing.
- **Recordings and transcripts stay in your network** when the speech service runs there too, unless you send them out:
  with a webhook, for example, or to an outside AI provider for the dashboard's chat.
- **Targets** — `make all` (pulls) · `make dev` (builds from this checkout) · `make lite` ·
  `make probe` (full-journey smoke) · `make down` · `make help`. Expose the dashboard via a TLS reverse proxy for
  production; full guide in the [docs](https://docs.vexa.ai).

---

## 🆚 How Vexa is different

The crowded "AI second brain / self-hosted knowledge base" space is full of excellent tools for
reasoning over documents you *already have*. They work on
transcripts other tools produced. That's the whole point: **capture is the moat, and it sits
upstream of where a document-RAG tool's architecture even starts.**

Against the tools developers actually weigh for meeting capture:

| Capability | **Vexa** | Hosted APIs (e.g. Recall.ai) | DIY (Whisper + your own bot) |
|---|:---:|:---:|:---:|
| Self-hosted / own your data | ✅ | ❌ their cloud | ✅ |
| Real-time transcript API | ✅ | ✅ | 🟡 build it |
| Joins **Meet + Teams + Zoom + Jitsi** | ✅ Meet, Teams · 🟡 Zoom, Jitsi | 🟡 varies | ❌ enormous effort |
| Speaker attribution | ✅ | ✅ | 🟡 build it |
| Open source | ✅ Apache-2.0 | ❌ | ✅ |

Vexa is a **permissively-licensed (Apache-2.0)
meeting-bot-API server** that is **self-hosted × real-time × multi-platform.**
And it's *complementary* to the document-RAG and "second brain" tools — feed them Vexa's clean,
attributed transcripts and let them do what they're good at.

The full field — including [Attendee](https://github.com/attendee-labs/attendee) (the other
meeting-bot API, source-available under the **Elastic License 2.0**, which does not permit providing
it to third parties as a hosted or managed service) and the local-notetaker tools — is mapped
honestly, trade-offs and all, in [How Vexa compares](https://docs.vexa.ai/comparison).

---

## 🏦 For regulated enterprises

For banks, healthcare, government, and anyone in a regulated industry, the meeting-AI question
isn't "which cloud" — it's "how do we get this **without** a cloud." Vexa runs on
your own servers, with your own speech service: an open alternative to Microsoft Copilot. The call itself still runs at Google, Microsoft or Zoom.

You don't compete with a notes app here — you replace **Microsoft 365 Copilot** and **Zoom AI
Companion** on the axes they structurally can't move:

| | **Microsoft 365 Copilot / Zoom AI Companion** | **Vexa** |
|---|---|---|
| Deployment | Vendor cloud only | Your cloud, your VPC, or your own servers |
| Speech-to-text | Vendor-hosted, fixed | **Bring your own** — the bundled GPU or CPU unit, or any compatible service |
| Commercial model | Rented, per-seat subscription | **Owned** — Apache-2.0, no per-seat tax |
| Adaptable | Generic; no custom vocabulary; vendor roadmap queue | **Your engineers extend it directly** — domain vocabulary, underserved languages, custom workflows |
| Meeting platforms | Teams-only / Zoom-only | **Meet + Teams + Zoom** (Zoom's sound and transcript not yet shown with this release; + Jitsi, tried with synthetic speakers only) |
| Data control | Transits the vendor's cloud | **Recordings and transcripts on your servers**; the sound goes only to the meeting platform and the speech service you set, unless you send it elsewhere |
| Extensibility | Closed black box | Open source, API-first |

What that means in practice:

- **No meeting data goes to us when the speech service is your own** — your infrastructure, your transcription service.
  With a token from vexa.ai, the sound of your meetings goes to Vexa's hosted speech service, which uses
  Cloudflare Workers AI to turn it into text. Cloudflare processes it on its global network, so no region can be
  chosen. See https://vexa.ai/legal/subprocessors. To keep the sound inside your own network,
  [run your own speech service](https://docs.vexa.ai/deployment#transcription-the-separate-gpu-unit).
  Small calls still go out either way, such as this one: sign-in looks up a photo at Gravatar (`VEXA_PERSON_GRAVATAR=false` stops it).
  What can still go out, and to whom, is [listed](https://docs.vexa.ai/review/what-is-stored#what-leaves-the-install).
- **Adaptive** — your engineers implement requirements directly: domain vocabulary, underserved
  languages, custom workflows. No vendor feature queue.
- **Owned, not rented** — deploy once, extend without asking permission. No per-seat tax.
- **Scales inside your walls** — isolated bots in parallel on Docker or your
  Kubernetes/OpenShift cluster.

**Evaluate it for your org** — the artifacts a security review asks for, in this repo:

| Artifact | What it answers |
|---|---|
| [`shared/docs/calm/architecture.calm.json`](shared/docs/calm/architecture.calm.json) | machine-readable architecture (FINOS **CALM**) — every service and data flow, drift-gated in CI |
| [`.github/SECURITY.md`](.github/SECURITY.md) | how to report a vulnerability |
| [`.github/security-insights.yml`](.github/security-insights.yml) | OpenSSF Security Insights manifest |
| [`shared/docs/licenses/license-exceptions.json`](shared/docs/licenses/license-exceptions.json) | license gating: Category-A permissive deps, exceptions explicit |
| [`LICENSE`](LICENSE) | Apache-2.0 |

Full review page: [Security & compliance](https://docs.vexa.ai/security-compliance) in the docs.

> Vexa can run on your own infrastructure, with self-hosted speech-to-text and your own LLM.

---

## 📡 API reference

Every route is behind the gateway, authenticated with `X-API-Key`. Base URL: `http://localhost:18056`
(self-host) or `https://api.cloud.vexa.ai` (hosted).

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/bots` | Send a bot into a meeting (`platform`, `native_meeting_id`, `bot_name`, `language`, `task`, optional `transcribe_enabled` / `recording_enabled`) |
| `GET` | `/transcripts/{platform}/{native_meeting_id}` | Fetch the real-time transcript (poll while live) |
| `GET` | `/bots/status` | List running bots |
| `DELETE` | `/bots/{platform}/{native_meeting_id}` | Stop / remove the bot |
| `GET` | `/meetings` · `/recordings` | List meetings; list recordings (audio in your own storage) |

`platform` ∈ `google_meet` · `teams` · `zoom` · `jitsi`. The gateway also serves an **MCP endpoint**
at `/mcp` for agent clients ([docs](https://docs.vexa.ai/vexa-mcp)). Full reference:
**[docs.vexa.ai](https://docs.vexa.ai)**.

While a bot is in a meeting, `PUT /bots/{…}/config` changes its transcription language, `POST /bots/{…}/speak` says a
text aloud (a bot started with `voice_agent_enabled`, on a deployment with a text-to-speech service; not yet heard
in a live meeting with this release), `POST /bots/{…}/chat` writes to the meeting chat on Google Meet, Jitsi, Teams and Zoom
(experimental; not yet seen in a live Google Meet, Teams or Zoom meeting), and `/ws` streams
transcripts, meeting status and chat. See [Interactive bots](https://docs.vexa.ai/interactive-bots).

---

## 🗺️ Status & roadmap

Honest state of **Vexa 1.0** (mirrors the [status page](https://docs.vexa.ai/roadmap/status) — never aspirational):

| Capability | State |
|---|---|
| Bot joins **Meet / Teams** | ✅ Production |
| Bot in **Zoom** | 🟡 Joins; its sound and transcript not yet shown with this release |
| Bot joins **Jitsi Meet** (meet.jit.si + self-hosted) | 🆕 Transcripts seen with synthetic speakers; not yet tried with real participants |
| Real-time transcription (Whisper) + speaker attribution | ✅ Production — attribution is not guaranteed: the binder publishes an empty speaker rather than guessing (~4–7% of rows under heavy crosstalk) |
| Redis transcript streaming | ✅ Production |
| Recordings to your own object storage (S3; versitygw in Lite and Compose) | ✅ Available |
| **Runtime — Docker backend** (container per workload) | ✅ Production |
| **Runtime — Kubernetes backend** (Pod per bot) | ✅ Available; Helm in `meetings/shared/deploy/helm` |
| Live transcript feed as the call runs | ✅ Built & proven live |
| Calendar sync (ICS) · planned meetings · scheduled auto-join | ✅ Production |
| Shared meetings (invites, real-time feed) | ✅ Built & proven live |
| WebSocket: transcript, meeting status and chat on one socket | ✅ Available ([guide](https://docs.vexa.ai/how-to/stream-transcript)) |
| At-rest encryption (transcripts · recordings) | 🔵 Planned |
| Change a running bot's transcription language | ✅ Available |
| Send to the meeting chat (Google Meet, Jitsi, Teams, Zoom) | 🆕 Experimental; not yet witnessed in a live Google Meet, Teams or Zoom meeting |
| Speak in the meeting (Meet, Teams, Zoom, Jitsi) | 🆕 Served ([guide](https://docs.vexa.ai/interactive-bots)); not yet heard in a live meeting with this release |

✅ Production · 🟡 In progress · 🔵 Planned

How many abilities each area has. The full list, with settings and guides, is on the
[capabilities page](https://docs.vexa.ai/capabilities).

<!-- capabilities:start (written by shared/checks/tree/capabilities.mjs) -->

| Area | Works | Experimental |
|---|---|---|
| Meeting platforms | 13 | 11 |
| The meeting bot | 19 | 9 |
| Recording | 9 | 5 |
| Transcription | 19 | 0 |
| Speakers | 4 | 2 |
| Calendar | 7 | 0 |
| API and integrations | 20 | 0 |
| Users and access | 15 | 2 |
| Dashboard, extension and desktop | 12 | 0 |
| Brain | 0 | 31 |
| Installing and running | 17 | 1 |

<!-- capabilities:end -->

**Brain** (experimental) keeps what a group knows, its meetings included, as records, and decides in the
database who may see each one. `make all` above starts the meetings stack only. To run the Brain on one machine with
Docker Compose: `brain/shared/deploy/compose/brain install you@example.com`
([how](brain/shared/deploy/compose/README.md)); what it is: [`brain/README.md`](brain/README.md).

---

## 🤝 Community & contributing

- **Docs** — [docs.vexa.ai](https://docs.vexa.ai)
- **Discord** — [discord.gg/Ga9duGkVz9](https://discord.gg/Ga9duGkVz9)
- **Roadmap** — the [board](https://github.com/orgs/Vexa-ai/projects/2), grouped by contributor
  lane, with [milestones](https://github.com/Vexa-ai/vexa/milestones) as the version gates.
- **Contributing** — [a two-minute guide](.github/CONTRIBUTING.md): say what and why, show how to check it, sign off
  your commits. How a change lands and a release ships: [Delivery](https://docs.vexa.ai/governance/delivery).
- **Issues & PRs** — welcome. See [`.github/SECURITY.md`](.github/SECURITY.md) to report vulnerabilities.
- **Obsidian**: [obsidian-vexa-bridge](https://github.com/rennf93/obsidian-vexa-bridge) turns completed meetings into Obsidian notes or a knowledge graph, a third-party adapter; see [the docs](https://docs.vexa.ai/obsidian).

Vexa is built in the open. If you self-host it, extend it, or run it somewhere interesting,
we'd love to hear about it.

---

## 📁 Files at the root

| File | Why it is here |
|---|---|
| `VERSION` | the one place where the product's version is written; the checks hold every other place to it |
| `pnpm-lock.yaml` | every package of the TypeScript workspace by version and hash, so that every install gets the same ones |
| `tsconfig.base.json` | the TypeScript compiler settings that the workspace's packages extend |
| `turbo.json` | the order in which the TypeScript packages compile and test |
| `.claude-plugin/marketplace.json` | makes the repository a Claude Code plugin marketplace with one plugin, `meetings/clients/claude-plugin` |
| `glama.json` | names the maintainer for the Glama directory of MCP servers |
| `server.json` | Vexa's hosted MCP endpoint as listed in the MCP server registry |
| `osv-scanner.toml` | the dependency advisories the scan accepts, each with reason and expiry |
| `.gitguardian.yaml` | the files the secret scanner skips: content hashes, not secrets |

---

## 📄 License

[Apache-2.0](LICENSE). Own it, run it, fork it, ship it. It's an investment, not a rental.
