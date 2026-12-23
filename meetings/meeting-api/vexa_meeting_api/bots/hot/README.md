# hot: what each launch's bot runs

Per launch, meeting-api chooses the bot's join module, its page capture script and its values
(`join_policy`, `settings`) from one signed document, the rollout, and sends them in the bot's environment
as `VEXA_BOT_HOT_CONFIG`. Contract, trust, publishing and the comparison query:
[`bot-hot.v1`](../../../../shared/contracts/bot-hot.v1/README.md).

A launch takes the first variant whose `match` admits it and whose `percent` bucket it falls in, else the default. What a
variant does not name is the default's. The choice is written to `meetings.data.bot_hot`; what the bot really ran comes back
on its lifecycle events and lands in `meetings.data.bot_hot_ran`, with `joined` once it was in the meeting. A launch clears
both, and a meeting that is continued keeps those of the runs before in `meetings.data.bot_hot_before`.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `hot_bots.py` | `HotBots`: one launch, as its ordered steps; and a starting bot's confirm |
| `run_shape.py` | the shape of what one launch runs, as the row and the invocation carry it |
| `rollout.py` | the rollout is taken whole or not at all (`usable`), and how often it is read |
| `run.py` | a variant resolved to code and values, with its fingerprint and content hash |
| `choice.py` | which run a launch gets and why (`choose`, `confirm`), and the `data.bot_hot` record |
| `launch_config.py` | the launch document a bot receives, and its size limit |
| `report.py` | the bot's report of what it ran, reduced to what the contract names |
| `bounds.py` | the bounds tables, loaded by path, and holding values to them |
| `storable.py` | what text a database row can hold: the one place that knows |
| `verdict_watch.py` | the automatic stop's verdict kept fresh: one shared look, and what a process holds |
| `rollout_memory.py` | which launches write `data.bot_hot_used`, so a restart refuses an older rollout |
| `autostop/` | the automatic stop itself ([README](autostop/README.md)): `thresholds.py` its numbers, `outcome.py` what one launch says, `verdict.py` the judgement on one content, `stopped.py` the verdict on a whole rollout |
| `signed/` | a signed document read while the service runs, and which one is accepted ([README](signed/README.md)) |
| `ports.py` | `HotSource` (a deployment's storage) and `LaunchHistory` (the launches in the database) |
| `source.py` | `VEXA_BOT_HOT_SOURCE`: which source a deployment has (`s3`, or its own as `module:factory`), or none |
| `s3_source.py` | the source for an S3 bucket, used only when `VEXA_BOT_HOT_SOURCE` names it |
| `deployment.py` | the one `HotBots` made at start-up |
| `fakes.py` | a stand-in for a deployment's storage |
| `errors.py` | how a deployment's hot source fails |
| `store.py` | one name kept for the start-up code that still imports it from here |

## The rollout

`HotBots` reads `rollout.json` from the source at most every 15 s, and 1 s after a failed read, checks its signature and that
it is not older than one already used, and asks the source for the bundle links. So a new rollout, `off` included, reaches new
launches on every replica within 21 s, and within 25 s with one failed read between; while reads fail, the last good rollout
serves. A source only fetches bytes and makes links: everything it returns is checked here.

`VEXA_BOT_HOT_SOURCE=s3` reads an S3 bucket. It needs `BOT_HOT_BUCKET`,
`BOT_HOT_S3_ACCESS_KEY` and `BOT_HOT_S3_SECRET_KEY`, else Meeting API does not start; it takes `BOT_HOT_S3_ENDPOINT` (else
`S3_ENDPOINT`, else AWS S3), `BOT_HOT_S3_BOT_ENDPOINT` (the store as bots reach it) and `BOT_HOT_S3_REGION` (`us-east-1`). It
reads only `rollout.json` and keys under `bundles/`, and makes links only for the latter, good for 300 s. It uses these two keys
and no other AWS setting or file (a proxy in `HTTPS_PROXY` / `HTTP_PROXY` is used, except for hosts in `NO_PROXY`), and its errors carry no credential, object key, address or link. Give it a credential that may
only `s3:GetObject` those objects: a link carries the access key's id.

A rollout is taken whole or not at all: one that breaks the contract, names a bundle it does not hold, has a value outside the bounds
or two variants with one name is refused, and the last good one stays. So a setting is published only when the meeting-api in
production has it in its tables. One that says `off` is taken whatever else it holds.

## What a starting bot runs

A bot asks as it starts, at `POST /bots/internal/hot/launch`, with the same credential as its lifecycle events. The answer is
the run recorded at its spawn, never chosen again: that run with fresh links while the rollout in force holds it with the same
fingerprint and it is not stopped; else the default; else the image. A bot that waited for capacity does not start with
expired links, and a bundle stopped since its spawn does not run. The bot runs only the bundles of this answer (the image's own
without one) and reports `confirm`: `same`, `changed` or `unanswered`. A launch that ran something other than its recorded run
says nothing about that run to the automatic stop. The values the environment carried stay applied: the bot reads them before
it can ask.

## The automatic stop

No launch gets a variant before the automatic stop has been worked out for the rollout: until then the launches wait for one look at
the database, at most 3 s, and run the image if it fails (`stops_unknown`); the next look is 5 s later. A verdict serves for 600 s
while later looks fail; after that too no variant is chosen until a look answers.

**What a stop holds until.** The process that found it passes the content over for good, under any name. Nothing writes it down, so a restarted process works
it out again from the launches of the last 30 days, and can find less: a launch chosen before the stop joined after it, a row of
failures was deleted with its account, or 30 days went by. So whoever watches publishes a rollout without the content at once:
the deployment's monitor tells them, and its publisher keeps the stop and refuses the content from then on.

What can stop content without its being at fault: three accounts anyone can open, or three failures by anyone who knows a test room's
id. In a test room a bundle that reports nothing counts as a failure, since it may hang as it loads, and so do three bots that never
started. The result is always the image's own code.

## What a restart remembers

The first launches a process makes on a rollout, one for each of five accounts, write that rollout,
revision and SHA-256, to their meetings' `data.bot_hot_used`, which only rises, and after that one launch an hour. A launch counts as
written once its row is committed. A starting meeting-api asks for the newest of them. So:

- It lasts as long as the meetings do. With all of those rows gone, an older signed rollout put back in the source is accepted by the
  next start. Erasing a meeting's content keeps its row, and this key; deleting an account, or a planned meeting that has no
  content, deletes the row. Every process writes it again within an hour,
  and one that starts or takes a new rollout does so with its next launch.
- The read at a start grows by at most 24 rows a day for each process: 16,000 of them took 0.65 s on a test host, and the loader gives up after
  3 s. Then bots run their image; no older rollout is taken. The later step is one row of its own that only rises, which is a schema step.
- **A cleanup or a retention period for meetings must keep the newest row with `data.bot_hot_used`,** or first move what it
  holds to a row of its own.
- A rollout no bot was launched on is not remembered across a restart. An older one can then be accepted, as if the newer had
  not been published yet.
- The row is raised under its lock (`merge_data` in `bots/spawn/ports.py`): of two processes that launch one room at once, the newer rollout stays.
- **A revision signed too high** makes every process that used it refuse all normal ones, after a restart too. the publisher signs only
  the next one, so this takes a signature made another way. The way back, in this order: `VEXA_BOT_HOT_SOURCE` unset; every process that used it ended;
  `data.bot_hot_used` of that revision removed from the meetings, which is a write to customers' rows; then on again.
- Only a holder of the signing key or of write access to the source can put one there, and every rollout was once signed by the key's holder.

**Each environment must have a signing key of its own, a test stand too.** Nothing else tells their rollouts apart: one signed for a
stand with production's key is valid in production.

## Off

Off unless `VEXA_BOT_HOT_SOURCE` names a source. Unset, no rollout is read and nothing is added to a bot's
environment. Set but malformed, an unknown short name, not importable, or a factory that raises: meeting-api does not start, so a typo never
turns hot bots off unnoticed. A source that fails to read while the service runs is not a start failure. Nothing here can fail a spawn: whatever goes wrong, the last good rollout
serves, else the bot runs its image. While the source is away, a process that had a rollout keeps it, with no maximum age, and one
that starts then runs bots on their image until it can read: for that time two processes run different things.

## Who is warned

The log events below are for looking things up, since production sends log events to nobody. What warns is
the deployment's own monitor, from the launches in the database: content that fails, launches that carry an older
revision than the published one or none, and itself when it cannot tell. The events: `bot_hot_rollout_refused` (once for each refused signed rollout, by revision and SHA-256),
`bot_hot_rollout_refused_stale`, `bot_hot_variant_stopped`, `bot_hot_variant_refused`, `bot_hot_account_stopped`, `bot_hot_failing`, `bot_hot_autostop_unread` and
`bot_hot_launch_failed`.

`bot_hot_confirm_failed` is logged when a starting bot's question fails.

Meet's respawn on a new pod (`lifecycle/meet_respawn`) reads its numbers from the same join policy.
