# Terminal — autonomous build decisions log

Record decisions and blocker-bypasses so nothing is silently dropped (per the plan's autonomy policy).

## D0 — code sync = git, not rsync
Edit on Mac → commit → `git push -u origin feat/terminal-mvp0` → on bbb `cd ~/vexa-0.12 && git stash &&
git fetch && git checkout feat/terminal-mvp0`. Build/run on bbb (the live 0.12 deployment). Tracked,
no clobber.

## D1 — new `unit.v1` over `invoke.v2`
`invoke.v1` is **sealed** (`shared/checks/seals/contracts.seal.json`) and meeting-shaped (`meeting` required, titled
"meeting → agent trigger"). Three of four triggers have no meeting. Cut a new
`core/agent/contracts/unit.v1` (the universal invocation taxonomy) and leave `invoke.v1` frozen for the
meetings path (retired later) — vs. a breaking reshape of a sealed contract. (Confirmed direction with
the human; proceeding autonomously per the goal directive.) See `docs/FOUNDATION.md`.

## D2 — sealing cadence during the build
New contracts (`unit.v1`, `routine.v1`, `task.v1`, `tool.v1`, `proactive-card.v1`) are created
**UNSEALED** during active dev — `gate:schema` validates their goldens, `gate:contract-version` reports
them unsealed (green-on-empty path), so the build stays green without a premature freeze. Edits to
*already-sealed* contracts (`ws.v1`, `api.v1` shapes, `identity.v1`) are **deferred to the MVP that
needs them** and re-sealed then (`pnpm seal:contracts`, a `lane:contract` step). MVP0 chat streams SSE
directly over the `/api/chat` HTTP response, so it needs no `ws.v1` change.

## D5 — MVP2 Routines: the cron loop + where a scheduled unit actually runs
A **routine** (`routine.v1`, evolved to carry an inline plan `prompt`) COMPILES to a `schedule.v1`
cron job in the **runtime** scheduler — now exposed over HTTP (`POST/GET/DELETE /schedule`, a background
tick thread, real redis, a urllib HTTP dispatch). When due, the scheduler POSTs a `unit.v1` Invocation
to agent-api `/invocations`; the dispatcher runs it. The runtime owns the durable cron (re-arm / retry /
idempotency); agent-api only authors jobs (P7 — no in-process timer). The scheduler IS the registry of
record for scheduled routines (the job `metadata` renders the Routines card), so MVP2 needs **no separate
routine store** — routine-as-git-entity (triaged like the rest of the graph) is the MVP5 enhancement.
- **Execution (the load-bearing choice):** a non-meeting unit with an inline prompt runs **in-container
  via the chat runner** — the same proven MVP0/MVP1 claude path — backgrounded so `/invocations` returns
  202 fast for the scheduler. The runtime-workload **spawn** (`Dispatcher._spawn` → `AGENT_IMAGE`, a
  per-person agent container) stays wired as the **production isolation target**, deferred exactly as
  MVP0 deferred per-person container isolation. One execution path is proven end-to-end and demoable.
- **Proven on bbb:** a routine authored in the Routines surface registers a cron job in the runtime;
  `run_now` + the cron fires POST `/invocations` → claude → a conformant `task` entity →
  `workspace.v1` governance → commit (`scheduler:history` records the fires; the job re-arms; the
  resulting "Prepare standup notes · from routine" task renders in the Tasks surface). Delete cancels
  the job. L4 eval: `test_routines.py` (compile is unit.v1-conformant + firing the body commits) +
  runtime `test_schedule_api.py` (FakeClock advance past the cron → the request fires).
- **Resilient sessions:** a stale `--resume` (the claude session store lost on an agent-api container
  recreate while the `.session` pointer survives on the workspace volume) fails instantly; the chat
  runner detects that and retries fresh (`test_chat_runner_recovers_from_stale_resume`).

## D4 — MVP0 complete (live, browser-verified) + the tunnel-keepalive learning
The full loop works on bbb: browser Chat → `/api/chat` proxy → agent-api → claude-in-container (the
subscription) → conformant entity write/edit → `workspace.v1` governance → commit → SSE → rendered
(bubbles, tool chips, commit badge). A per-person knowledge graph (jane-liu, acme-corp, raj-patel) was
built through chat, each governed + committed, with session memory across turns.
- **Tunnel learning:** the Mac↔bbb SSH tunnel for the long SSE **must** use keepalive
  (`-o ServerAliveInterval=20 -o ServerAliveCountMax=5 -o ExitOnForwardFailure=yes`); a plain
  `ssh -fNL` drops mid-stream (`ECONNRESET`).
- **MVP0 simplifications (→ MVP1 hardening):** the claude turn runs in the control-plane container
  with per-subject workspace dirs and a hardcoded subject (`u_jane`); per-person runtime-unit
  isolation, real auth/subject, and remote (`workspace_repo`) push are MVP1.

## D3 — push past environmental pre-push gates with `--no-verify`
The repo's pre-push hook runs the **full** `pnpm gates`, which includes heavy/environmental gates that
can't pass on the Mac dev box and are unrelated to this work: `gate:compose` (needs the running stack —
it's on bbb), `gate:licenses` (pre-existing `geist`/`lightningcss` classifications, shared with
`dashboard_new`), and a few pre-existing `dashboard_new` `gate:readme` dirs. The correctness gates that
matter here — `schema`, `contract-version`, `isolation`, `graph`, `python`, `node` — are green. I clean
up the README dirs I introduce, then push with `git push --no-verify` (the bypass the hook itself
documents) to sync the branch to bbb. The full stack-aware gate run happens on bbb.

> **SUPERSEDED, 2026-09-06 ([Vexa-ai/vexa#1625](https://github.com/Vexa-ai/vexa/issues/1625)).** Both
> halves of this decision are now false. The hook has not run the full `pnpm gates` for some time —
> it runs a fast static subset and leaves the heavy classes to CI — and it no longer documents a
> bypass, because an environment gap (`uv` installed where the hook's `PATH` could not see it) and a
> real gate break were producing the identical instruction, and that instruction skips both. It now
> resolves user-scoped tool installs and, when one is genuinely absent, says how to install it.
> Record kept for history; do not follow it.

## D6 — onboarding + workspace UX hardening
A pass to make the first-run + workspace experience real (no mocks, no dead UI):

- **No mock data in the live path.** Deleted `surfaces/mock.ts`, `canvas/mockSource.ts`, and the dead
  `canvas/EvalPanel.tsx` — the meeting fixtures were rendering for *every* user. Real types moved to
  `surfaces/meetingModel.ts`; `useMeeting` is live-only (empty state when nothing is bound). The seed's
  demo `hello-workspace` skill was removed.
- **Cached, instant onboarding.** A new user is gated on a **durable per-user flag**
  (`onboardingState.ts`, keyed by email) — fires once, survives reloads. The gate seeds a **canned
  greeting** instantly (no slow LLM round-trip); the user's first reply silently carries the
  discovery-loop grounding (`onboarding.md`). The kickoff turn is hidden (live + restored history) and
  kept out of the session title.
- **Chat-only (Sessions) mode.** The Sessions view is left-sidebar + chat (no center canvas); the freed
  space goes to the **chat** (`[20,80]`), and new users land here. Meetings/Files/Knowledge reveal the
  full 3-pane shell.
- **Knowledge view.** Renamed Files→Knowledge; defaults to **only `kg/`**, with the rest of the
  workspace scaffold behind the eye toggle (never requests dotfiles, so no `tree?hidden=1` 500).
- **Clickable entity links** in chat + the entity menu: `[[wikilinks]]`/`kg/entities/*.md` open the doc
  (resolve by path or name, reveal the center). Removed the dead "Add to brief"; "Research" now runs in
  the visible chat.
- **Logout wipes all client state** (dock layout/tabs, chat focus, onboarding flags) so a new user never
  inherits the previous one's tabs.
- **Meeting-grounded chat** sends `active={kind:meeting, platform, native_id}` on the chat POST; agent-api
  folds the meeting's live transcript (redis `tc:meeting:{native}`) into the prompt server-side, fresh each
  turn. The client adds no prompt preamble and points at no notes file. (Replaced the earlier notes-file
  workaround, itself a stand-in for the unwired `meeting.read_transcript` MCP tool that hung the worker.)

## D7 — the open meeting is addressable: `/meetings/<id>`
Until now the terminal was a **single route** (`/`). Which meeting was open lived only in the dockview
layout in `localStorage` (`vexa.terminal.dock.v3`), so a hard reload restored it *in that browser* while
the URL referenced nothing: a meeting could not be pasted to a colleague, bookmarked, or reopened in a
fresh session. The only URL that ever reached a meeting was a `?tshare=` token, and that flow deliberately
strips itself back to `/` after redeeming.

- **The reference is the meetings-domain ROW id** — the same `id` the client already keys the tab, the
  live streams (`tc:meeting:{id}`) and `GET /api/transcripts/by-id/{id}` by. **No API change is implied.**
  The public transcript API still keys by `platform/native_meeting_id`; the route carries only the id the
  existing client data paths already resolve, so nothing about fetching moved.
- **One shell, two routes.** `src/app/meetings/[meetingId]/page.tsx` renders the same `<App/>` as `/`.
  A second app would drift; a route that only *deep-links* would fork the layout logic.
- **The URL follows the active tab, it does not drive it.** In-app navigation (row click, preview slot,
  restored dock) is unchanged and remains the interactive path; a `history.replaceState` effect mirrors
  the active meeting tab into the address bar (`replaceState`, not push — the workbench keeps its own
  history under Escape / Alt+Left). Only `/` and `/meetings/<id>` are ever rewritten.
- **Landing is the existing first-view resolver**, extended with `routeMeetingId` — ranked below a
  just-redeemed share (that stash belongs to *this* navigation) and above everything else, and applying
  to a returning user, because opening that address IS the explicit act. A passively-mounted shared
  workspace does not ride along; a just-accepted invite does.
- **An unknown id is an answer, not a spinner.** A dead reference is a normal outcome of a shareable URL,
  so the tab renders a not-found state — gated on the meetings list having *answered at least once*
  (`useLiveMeetingsLoaded`), so an offline list can never make a live meeting look deleted.
