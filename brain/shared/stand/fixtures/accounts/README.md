# Fixture · accounts (version 1)

Accounts to meter usage on, and two flat groups to count. On the clean layout (node, link, fact, closure) plus the spike's `meter` table.

| | |
|---|---|
| Generator | `gen.sql`, run with `-v M=<members of the big group>` |
| Seed | None needed: the generator makes no random choice. Every row follows from its position |
| Size used | M=1,000,000 (A13) |
| Shape | 1,000 accounts (nodes 1000 to 1999); one hot account (100); accounts 101, 102, 103 for the exact runs; 104 for the refused path; a billing group (10) that may change every account; caller 2 in it, caller 3 with no rights; a group of 10,000 members (20) and a group of M members (21) for `count` |
| What it does not hold | Limits and usage. The spike writes those as facts through the application role, because writing them is what it tests |
| Ids | 64-bit integers. "all" is node 1 |
| Checksum | `CHECKSUM`: per size, row counts of node, link, fact, closure and a hash of a sorted sample |
| Load | `$FIXTURE load accounts <db> M=1000000` after the spike's `schema.sql` |
| Used by | A13. Planned: G5, U7 |

This is A13's generator, moved here unchanged. Membership of the two count groups is flat, so the generator writes `closure` directly with the trigger off; that shortcut is the generator's, not the model's.
