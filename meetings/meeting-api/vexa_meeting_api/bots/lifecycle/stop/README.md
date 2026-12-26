# lifecycle/stop

A person presses stop once and means the meeting: every bot they have in that room is asked to leave, and
whatever may not have heard is torn down after the answer. The stop never moves the status of a meeting that has
a bot; the bot's own ending event does that.

| File | Why it exists |
|---|---|
| `router.py` | `DELETE /bots/{platform}/{native_meeting_id}`, the idempotent answer, and the HTTP status of each failure |
| `request.py` | `MeetingStop.stop_meeting`: the stop as its ordered steps |
| `intent.py` | writing `stop_requested` on a row, and announcing `stopping` |
| `endings.py` | rows the stop ends itself because no bot will report: a plan, an unstarted request, a Meet meeting between pods |
| `teardown.py` | after the answer: delete the workloads of bots that may not have heard |
| `commands.py` | the leave command, and the channel it goes on |
| `user_stop.py` | what a user stop means for status (lifecycle.v1): reason `stopped`, never a failure |
| `ports.py` | `StopRows`, `Workloads` |
| `errors.py` | `CommandBusUnavailable` |

Import from the file that has the name. The folder's `__init__.py` exports nothing: `bots/spawn` and this folder
use each other, and an import of the whole folder would close that circle.

The meeting delete and the account erase stop a bot through `router.stop_meeting`, which raises the same HTTP
answers as the route. Log events (span `bots.stop`): `stop_cancelled_planned`, `stop_evicted_siblings`,
`stop_workload_teardown_failed`, `stop_workload_teardown_unconfirmed`.
