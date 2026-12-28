# records

What a record remembers. The rules are in [`core/sql/records`](../../sql/records/README.md).

- `confirmed.py`: what a person confirmed is written once, by the database, with the edit it confirms
- `earlier_body.py`: each edit keeps the text before it once, in node_rev; it comes back by revision and with its edit's fact, to holders of change only; an erase leaves none
- `erase_hooks.py`: the webhooks an erase switches off are found also on a group the person has left
- `erase_stopped_first.py`: an erase stops the person before the broker is told to end what is theirs, and takes the stop back when the broker refuses
- `erase_holds.py`: an erase that has begun to end things outside ends erased, also when its transaction dies after the outside step
- `erase_landing.py`: a setup in force does not stop the erase of its maker; for others it stays in force
- `erase_landed_name.py`: an erase takes the kept names of the landings it removes, and no others
- `erase_kept.py`: what a package keeps for its books stays, with no link to the person who deleted themselves
- `erase_keeps_no_permission.py`: no package keeps a permission, a connection or a credential of a person who deleted themselves
- `erase_sign_in.py`: a person's own delete takes their sign-in record and their budget
- `erase_own_service.py`: erasing a person takes the records a service kept for them
- `erase_beside.py`: an erase beside twelve writers makes none of them wait and leaves no row of what it erased; the application cannot lift its guards
- `erase_writer.py`: an erase beside a writer that holds one search lock and then waits for a row of the erased ends, and so does the writer
- `first_fact.py`: whether a record was made by the write that asks is read from its first fact, and is what its creation says
- `filing.py`: writes that file only new records of their own go side by side; one that moves an older record goes alone
- `group_keys.py`: a record in a group's names is made by a member only, and the group may change it
- `hands.py`: a record's hands, asked of its facts, answer what an install asks; after an erase the person's hand on what stays is the tombstone's edit
- `history.py`: every change leaves who and when, written by the database; it is not skipped, changed or forged
- `kept_answers.py`: an answer kept for a resend is read by its caller only and goes after its term; a use of a limit is on its counter alone
- `keeping.py`: only a `keeps` link holds a record from its end; the refusal names only what the caller may see; a tie to an owner needs sight of the owner
- `key_last.py`: a key that was used before is found by its last use
- `keys.py`: one key leads to one record in each set of names; another name for it leads there too
- `life.py`: a record's head follows its history; only who may change it sets what people set, only who may see it reads it; the rebuild puts a wrong head right
- `made_tables.py`: every made table is listed once, its check is 0 on a working brain, a fault is counted and one rebuild with the door shut puts it right
- `locks.py`: a write takes the locks it needs at the start, in one order
- `nesting.py`: who is in which group, and what is in which collection, at any depth, is always what the links say; no write goes around it
- `nesting_repair.py`: a fault in that table is found, named and repaired, and nothing else is touched
- `used_day.py`: the day a record was last used moves with a write, a person's statement or an opening by one who sees it, never with the Brain's own work
- `request_once.py`: a write that is sent again with the same request id is done once
