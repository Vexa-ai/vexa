# erase

The erase: what it takes, what it leaves to heirs, and the queue of deletes people start themselves.

- `erase.sql` Erase: the one door through append-only. A caller erases themselves, nobody else.
- `heirs.sql` What an erase leaves behind: who takes the maker's place on a record that stays, and the records nobody may change for good
- `own-deletes.sql` The queue of the deletes people start themselves (api/signin/account_end.py): one row a start, by the start's hash. What the person
- `set.sql` What an erase takes: the records that are the caller's alone, the machines that stand for nobody, and the hooks to switch
