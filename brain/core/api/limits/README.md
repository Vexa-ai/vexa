# limits

What a caller may spend and write: budgets, limit rules, limits and the declared write rules.

- `budget.py` How much a caller may write: an open person's day, and what a fenced session may not touch.
- `limit_rules.py` The rules of the operator's limits: the names the core reads, the floor of each, and the check of a record against them.
- `limits.py` The operator's limits, kept as one record.
- `write_rules.py` The write rules that packages declare: what they let through the open fence, and where they differ from the core's own answer.
