# autostop

The automatic stop: content that joins badly is no longer chosen. No key and no write: it is worked
out from the launches already in the database, so every replica and every restart reaches the same verdict.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `outcome.py` | what one launch says about the run it was given: the bot got into the meeting, it did not, or the launch says nothing (not the variant's doing, or not over) |
| `stopped.py` | the verdict on a whole rollout, by content: every run's launches read from the database and judged against the default's launches of the same days |
| `thresholds.py` | the automatic stop's numbers, all in one place: how many failures stop a content, how much worse it must join than the default, and how long a capture bundle may hear nothing |
| `verdict.py` | the judgement on one content's launches: stopped for everyone, passed over for single accounts, or only said to be failing on a platform |

A verdict is on content (`Run.content`: the SHA-256 of the canonical JSON of a run's bundles and values, without its name or
match) and counts the launches of that content under any name. So stopped content published again under a new name, or put back
by going back to an earlier revision, stays stopped, and the launch falls back to the default, or the image; each such refusal
is logged once per revision and variant (`bot_hot_variant_refused`). Launches recorded before the content was written count by
their fingerprint only.

The launches counted are the ones whose bot reported running exactly what it was given (a fallback to the image says nothing
about the variant), and in a test room also a bundle's that reported nothing. A meeting that is continued counts each of its
launches; the pods of one Meet respawn count as one, the last. A verdict is worked out from the launches of the last 30 days, so
it can lift itself; within a process it holds ([What a stop holds until](../README.md#the-automatic-stop)).

It watches joining, the one outcome every launch has, and for a launch whose capture bundle is not the image's, that audio
flowed within the window of the join. A variant that only changes transcription or names is judged by its transcripts, not here.

`VEXA_BOT_HOT_AUDIO_WITHIN_S` (seconds, held to 60–3600; unset: off) sets that window and turns on the judgement of running
launches: a bot that reports `audio_signal` sends its report again as a repeated `active` when audio first flows, the lifecycle
callback writes only that report (`data.bot_hot_ran`, while the row is `active`), and a launch with a capture bundle in the
meeting longer than the window without audio counts as failed before it ends. Unset, nothing is judged before the launch is over
and the window is 5 minutes.

No account stops a variant for the others: in the row of failures one account counts for at most 5, so the row is full only
with three accounts in it. The joined shares are counted per launch, and must stay apart with any one account's launches left
out. An account whose own meetings fill the row alone is passed over for that variant, until 7 days after its last of them, or
until they are no longer among the 400 launches read.
