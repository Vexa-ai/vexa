# steps

The steps an automation runs, one file a kind of step, and the values they fill.

- `grant.py` The grant step, and the account a step targets: what a person's Grant lets a run do, checked in the write's own transaction.
- `mapping.py` Steps that map a service's answer onto records.
- `request.py` The step that calls a service through the credential broker, and pages through its answer.
- `run.py` A run: its steps in their order, each once, and how it ended, filed on its automation.
- `sealed.py` Steps that copy sealed records and check the copies.
- `totals.py` Steps that write a total over linked records.
- `values.py` What a step writes, worked out from its declaration: its fields, its source, its keys; and whether an account's collection may take it.
- `write.py` The steps that write records: make one, act on one, fetch a page into one, set a field.

## Also in this folder

- `step_values.py` What a step writes, worked out from its declaration: its fields, its source, its keys; and whether an account's collection may take it.
