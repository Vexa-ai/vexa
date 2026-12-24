# bot-hot.v1 — changing meeting bots without a new image

Two kinds of change, one way to deliver them:

| | What | Bounded by |
|---|---|---|
| **values** | `join_policy`: every joining retry and timeout · `settings`: transcription, speaker names, capture | one table each, in the code that reads them: [`join-policy.bounds.json`](../../../bot/modules/join/src/join-policy.bounds.json), [`settings.bounds.json`](../../../bot/hot/settings.bounds.json) |
| **values for one language** | `settings_by_language`: `{"en": {"teams": {"submitIntervalSec": 1}}}`, used once the meeting's language is known (the one it is set to, else the one detected); the rest is `settings` | the same table; only what it marks `per_language` |
| **bundles** | signed code: `join` (the `@vexa/join` module) · `capture` (the script the bot injects into the meeting page) | a signature by a key baked into the bot image |

## How it flows

```
bot-hot (the key's holder) ──► object store: rollout.json (signed), rollouts/rev-<n>.json, bundles/<sha256>.js
meeting-api (bot_hot)      ──► reads rollout.json (≤ 30 s), checks its signature, picks this launch's share,
                               sends Launch in the bot's environment: VEXA_BOT_HOT_CONFIG
bot                        ──► applies the settings; when the launch names a bundle, asks meeting-api what to run now
                               (POST /bots/internal/hot/launch, its MeetingToken, 3 s): the run recorded at spawn as the
                               rollout in force resolves it, with fresh links, or the default's when that run was stopped
                               since. Fetches and verifies the bundles of that answer only; no answer runs the image's own.
                               Says what ran on every lifecycle.v1 event: `bot_hot` (Report, with `confirm`)
meeting-api                ──► meetings.data.bot_hot (the choice) · bot_hot_ran (what ran) · stops a bad variant
```

**It is not part of `invocation.v1`.** A bot refuses an invocation with a field it does not know, so a new
field there would stop every older image from starting. An environment variable it does not know is
ignored: an image that predates this contract runs as it is, and reports nothing, so it is not counted.

## Trust

- The bot runs a bundle only when all of it checks out: a key in the image's `hot/keys.json`, a URL under
  its `bundle_urls`, no redirect, the sha256, the Ed25519 signature over
  `<kind>-bundle.v1\n<sha256>\n<version>\n<api>`, the `api` the image was built for (join 3 since Vexa 0.15, capture 1), and
  every function the bot calls. Any failure runs the image's own code with a typed reason. It never fails a launch.
- meeting-api reads only a rollout signed by a key in `VEXA_BOT_HOT_KEYS`, over
  `bot-hot-rollout.v1\n<payload>`, and never one older than it has already read. It pins every bundle by
  sha256, and refuses a rollout that breaks this contract or has a value outside the bounds. An unreadable or
  refused rollout keeps the last good one; with none, bots run the image as it is.
- meeting-api and the bots only read what the deployment's source holds (meeting-api through `VEXA_BOT_HOT_SOURCE`, the
  bots at the links it makes). Only the holder of the signing key writes it. meeting-api comes with one source, for an S3
  bucket: `VEXA_BOT_HOT_SOURCE=s3`
  ([its settings](../../../meeting-api/vexa_meeting_api/bots/hot/README.md)).
- Every environment, a test stand too, must have a signing key of its own: nothing else in a rollout or a bundle says where it is for.
- The repository's `hot/keys.json` is empty: a stock image never downloads anything.

## The rollout

A launch takes the first variant whose `match` admits it (`test_rooms`, `users`, `workspaces`,
`everyone`, narrowed by `platforms`) and whose `percent` it falls in (a stable hash of variant, person and
meeting), else `default`. What a variant does not name is the default's. `off: true` sends every bot the
image's own code and values.

**Automatic stop.** meeting-api counts, per variant, the launches that really ran it. A variant with 3
failures in a row in a test room, or 15 different meetings in a row anywhere, or that joins clearly less often
than the default's launches, is no longer chosen and an error event says why. It needs no key: it only stops
choosing. The same code and values stay stopped until a variant with another name or content is published.

- In the 15, one account counts for at most 5, so it takes three accounts: no one stops a variant for others.
- The joined shares are counted per launch, not evened out per account: an account with many launches weighs more. The
  variant stops only when it has 40 launches a side and is 10 points under the default also with any one account's
  launches left out. Two accounts with many launches can still carry it.
- An account with 15 of its own meetings in a row not joined is passed over for that variant alone: it gets the
  default, or the image when the default is what fails. It ends when other content is published, when those
  launches are no longer among the variant's newest 400, or 7 days after the last of them: then the account meets the
  variant again, and one more failure passes it over for 7 days more.
- A launch whose capture bundle is not the image's also fails when it joined and no audio flowed within 5 minutes of the
  join (the bot's `audio_ms` / `no_audio_ms` on its report). One that left sooner without audio is not judged by it.
  With `VEXA_BOT_HOT_AUDIO_WITHIN_S` set on meeting-api (seconds, held to 60–3600), that is the window, and a launch is
  judged while it runs too: a bot that reports `audio_signal` sends its report again, as a repeated `active` lifecycle
  event, when audio first flows; one in the meeting longer than the window without it failed. Unset: as above.
- 8 meetings in a row not joined on one platform is an error event and stops nothing: a platform with few
  launches fills the row of 15 slowly, and another platform's joins end it.

The bounds are in meeting-api's `bots/hot/autostop/`.

## Publishing

```bash
pnpm --filter "@vexa/bot..." build                                   # the capture script is a build output
alias bot-hot='pnpm --filter @vexa/bot bot-hot --store /srv/bot-hot'
bot-hot publish join --version join-7 --key k.pem --key-id hot-2026-12
bot-hot rollout --add-test-room google_meet:abc-defg-hij --key …
bot-hot rollout --variant join-7 --join join-7 --test-rooms --percent 100 --key …
bot-hot rollout --variant join-7 --everyone --percent 50 --key …
bot-hot rollout --default --join join-7 --key …
bot-hot rollout --default --settings '{"names":{"claimMinShare":0.7}}' --key …
bot-hot rollback --key …          bot-hot off --key …          bot-hot status
```

`bot-hot` writes to a folder only (`--store <dir>`); copying it to where the deployment serves it from is the
deployment's own step. Before it signs, it checks every value against the bounds tables of the checkout it runs in, and
refuses one out of bounds or one a table marks `hot: false` (a value that changes what a customer is billed or limited
to, what is recorded or kept, or what people in a meeting are told). The exceptions change billed time and are hot all the same:
`capture.maxActiveMs`, `capture.neverHeardWindowMs` and `capture.peopleStillHereWindowMs` ([how](../../../bot/hot/README.md)), and the eight join-policy
values that say when a bot counts as removed from the call: `google_meet.removalReads`, `zoom.removalMisses`,
`zoom.removalGraceMs`, `jitsi.removalMisses`, `jitsi.notJoinedReads`, `jitsi.removalGraceMs`,
`nextcloud_talk.removalReads` and `nextcloud_talk.removalGraceMs`. meeting-api refuses such a rollout too, and the bot,
which holds the tables of its own image, is the last check: it drops any such value from a launch.

Without `--key` the same commands take `--propose <dir>`: they write the next rollout unsigned, with any
new bundles, for the key's holder to check and publish.

## Comparing variants

```sql
with launch as (
  select l from meetings, lateral (
    select jsonb_build_object('bot_hot', data->'bot_hot', 'bot_hot_ran', data->'bot_hot_ran') l
    union all select jsonb_array_elements(data->'bot_hot_before')) x
  where id in (select meeting_id from meeting_sessions where session_start_time > now() - interval '1 day'))
select l->'bot_hot'->>'variant' variant, l->'bot_hot_ran'->'join'->>'source' ran, count(*) launches,
       avg(coalesce((l->'bot_hot_ran'->>'joined')::boolean, false)::int) joined
from launch where jsonb_typeof(l->'bot_hot_ran') = 'object' and (l->'bot_hot'->>'launched')::bigint > extract(epoch from now() - interval '1 day')
group by 1, 2;
```

`joined` is this launch's own. `status_transition` is the whole meeting's, so it says nothing about a launch that continued
a meeting; the launches before the last one of such a meeting are in `bot_hot_before`.

Read beside it how many accounts are passed over for each variant: several at once say something about the variant before
the row of 15 does.

```sql
select s.key variant, count(distinct user_id) accounts, min(created_at) since
from meetings, jsonb_each_text(data->'bot_hot'->'stopped') s
where created_at > now() - interval '1 day' and s.value like '% of this account%' group by 1;
```
