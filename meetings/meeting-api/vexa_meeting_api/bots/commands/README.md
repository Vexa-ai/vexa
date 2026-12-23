# commands

Commands to a running bot (acts.v1), and what became of them.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `act_results.py` | what became of a command the bot could not carry out (transcript.v1 `ActResult`) |
| `speak.py` | `POST` and `DELETE /bots/{platform}/{native_meeting_id}/speak`: say a text in the meeting, stop saying it |

## A command the bot cannot do

The bot answers `not_supported` on its signed stream: always for `chat_read`, `screen_show`, `screen_stop`,
`avatar_set` and `avatar_reset`, and for `speak`, `speak_audio`, `reconfigure` or a `chat_send` without an `id` where it
has no voice, no language to change or no chat. `outputs/transcripts/ingest.py` keeps the answer for an hour in Redis under
`acts:result:<meeting row id>:<action>`. No public route reads the answer: whoever publishes
a command on the bot's channel reads that key, or `ActResults.read`. No key means only that the bot has not said, as a
bot from before this answer never does. A later answer replaces an earlier one, so drop the key (`forget`) before
sending the same command again.

Tests: [`tests/`](tests).
