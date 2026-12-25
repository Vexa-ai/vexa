# commands

Commands to a running bot (acts.v1), and what became of them. Three more are sent where their routes live:
the leave in `lifecycle/stop/commands.py`, the language change in `lifecycle/reconfigure.py`, and chat_send in
`outputs/chat/`.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `act_results.py` | what became of a command the bot could not carry out (transcript.v1 `ActResult`) |
| `channel.py` | the channel a running bot listens on for commands (acts.v1), one per meeting, and the port that publishes on it |
| `errors.py` | why no bot can be addressed: the platform is not one we join, or the caller has no bot in the room |
| `fakes.py` | a command bus in memory, so a command can be sent with no Redis |
| `room.py` | the room a `/bots/{platform}/{native_meeting_id}` route names: on which platform, and which of the caller's bots are still running in it |
| `speak.py` | `POST` and `DELETE /bots/{platform}/{native_meeting_id}/speak`: say a text in the meeting, stop saying it; both refused unless `VEXA_BOT_VOICE` is on |
| `speak_body.py` | what a speak request says: its size, its text or audio, and the act they become |

## A command the bot cannot do

The bot answers `not_supported` on its signed stream: always for `chat_read`, `screen_show`, `screen_stop`,
`avatar_set` and `avatar_reset`, and for `speak`, `speak_audio`, `reconfigure` or a `chat_send` without an `id` where it
has no voice, no language to change or no chat. `outputs/transcripts/ingest.py` keeps the answer for an hour in Redis under
`acts:result:<meeting row id>:<action>`. No public route reads the answer: whoever publishes
a command on the bot's channel reads that key, or `ActResults.read`. No key means only that the bot has not said, as a
bot from before this answer never does. A later answer replaces an earlier one, so drop the key (`forget`) before
sending the same command again.

Tests: [`tests/`](tests).
