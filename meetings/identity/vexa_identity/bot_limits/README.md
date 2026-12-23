# bot_limits

What identity tells meetings before a bot starts: the account's limits.

Identity only states values. Meetings decides what they mean and enforces them.

| File | Why it exists |
|---|---|
| `capture_signal.py` | whether a bot records its capture signal: the raw stream kept for replaying a meeting offline |
| `doors.py` | the routes other services ask before a bot or a turn starts, and the operator's raise of one account's bot cap |
| `limits.py` | an account's cap and the deployment's admission settings, as identity states them to meetings |
| `raise_.py` | an operator's temporary raise of one account's concurrent-bot cap |
| `tests/` | the tests of this folder |
