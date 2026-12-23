# bot_limits

What identity tells meetings before a bot starts: the account's limits.

Identity only states values. Meetings decides what they mean and enforces them.

| File | Why it exists |
|---|---|
| `limits.py` | an account's cap and the deployment's admission settings, as identity states them to meetings |
| `raise_.py` | an operator's temporary raise of one account's concurrent-bot cap |
| `tests/` | the tests of this folder |
