# spawn/steps

The steps of the start of a bot, in the order `request_bot` calls them. The route uses three of them
to check a request before the start begins.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `spawn_request.py` | one request for a bot, as every step reads it: every argument of `request_bot`, and what each platform cannot do |
| `meeting_url.py` | the link the bot opens: checked when the caller sent it, built from the id when they did not |
| `hot_choice.py` | what this launch runs: the join code, capture code and values the signed rollout chose for it |
| `leave_times.py` | the times a caller asks for in `automatic_leave`, held to the longest this launch may last |
| `transcription.py` | where the bot sends audio to be transcribed, and in which language |
| `sign_in.py` | whether the bot joins signed in, and as whom: a bot account, the deployment's session, or a guest; and whether that bot can use the meeting chat |
| `participant_audio.py` | where the bot sends each participant's live sound, when the caller asked for it, and why it may not |
| `bot_account.py` | which bot account a bot joins as, resolved the same way for a fresh request and a queued one |
| `reuse.py` | continue the meeting already there: reopen its ended row instead of writing a new one |
| `authority.py` | ask the operator's service authority whether this run may start, and freeze its answer for the row |
| `meeting_row.py` | what the meeting row says when a run starts: one set of facts, shaped for each way a row is written |
| `seat.py` | count the caller against their ceiling and write the row, or queue the request when there is no seat |
| `bot_invocation.py` | the document the bot starts from, and the workload that carries it |
| `source_grant.py` | what an official source needs for this one meeting, made just before the launch; and its end, told once |
| `launch.py` | the bot's Redis address, and the workload named on the row before the runtime is asked for it |
| `stop_fence.py` | a stop that lands while the bot is being started wins: no bot is left in a meeting the user ended |
| `response.py` | the meeting as the caller gets it back: api.v1 `MeetingResponse` |

Nothing here imports `sql/`; the row is reached through the ports.
