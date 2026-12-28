# access

Who may see a record, and who may change it. Decided by the database, so no program in front of it can go around the answer.

## How it works

A right is a link: from someone, to a record, "see" or "change", with an end time if it has one.
It reaches the caller three ways: given to them, to a group they are in, or to everyone.
It reaches a record two ways: given on the record itself, or on a collection the record is in.

For example:

```
Anna ── member ──> Team ── see ──> Folder <── in ── Note
```

Anna sees Note: she is in Team, Team sees Folder, Note is in Folder. She cannot change it: nobody gave her side "change".
When any of the three links ends, she stops seeing it at once.

**Reading**

```
a read ──> who-sees    does the caller's side hold a right that reaches this record?
       ──> walls       the same check again, by PostgreSQL itself, if the query forgot to ask
```

**Changing**

```
a write ──> guard ──> decision: core_decide
                        laws    the same for every brain; nobody can change them
                        rules   what a session may do, by the way the caller came in
                    <── yes, or no with the reason
```

Both must say yes. A rule only ever closes something the laws allow. A package may reopen, for a kind of its own, what a session's
class had closed; it never gives what the laws refuse.

For example, Eve signed in this morning and nobody knows her. The laws let her give a right on her own note to anybody. The rules of
the class `open` close that: she may give it to herself and to a group only she is in.

## The tree

```
access/
  README.md         this page
  caller.sql        who is calling, and how they came in
  who-sees.sql      may the caller see this record
  operator.sql      who runs this brain, and what only they may do
  rules.sql         the table of rules, by the way a caller came in
  decision.sql      may the caller give, renew or end this right, or make a record in this group's names: the laws, then the rules
  guard.sql         stops every write of a link and asks the decision
  walls.sql         the second check, under every query
  joining.sql       how a person joins a group, and what a new account starts with
  lost-rights.sql   what ends when a person loses a right, by a hand or by the clock: the sweep reads only `hand`
  sight.sql         the sight a see link gives through a permission (link.via) ends with that permission
  right-ends.sql    when each right was taken away or ran out (rows made from the facts), and where the clock of lapses stands
  saved.sql         an answered write is on the disk: no login can switch that off
```

who-sees.sql, sight.sql and saved.sql stay three files because they load at three places in sql/order: who-sees before the walls,
which read it; sight after node_end and link_grant, whose rows it reads and ends; saved where sql/order puts it.

## What always holds

- One who may not see a record and one who asks for a record that does not exist get the same answer. A refusal gives its reason only
  to a caller who sees both ends.
- Every link takes its answer from `core_decide`, whether it is written or only asked about with `core_may`. An edit and a fact ask for the right to change the record (`who-sees.sql`).
- Where no rule speaks, the laws decide alone.
- What is closed to a person nobody let in, and to such a person's agent, always decides. The other rules of a class are counted first, and
  decide once the setting `write_rules_enforce` lists the class. No session changes that list.

## Checks that are still in the API

They decide before the database is asked, so a program that writes past the API writes past them: whose permission an automation acts by
(`grant_checks`, `grant_problem`), what is written for a person stays in their account (`account_checks`), and what a tool's step may
touch (`grant_ops`, `step_limits`).

## Also in this folder

- `consent.sql` The consents that hold now: one row for each consent to join a group that is not used and has not run out, so that a join reads the
- `signin.sql` What may be used once: the state of a sign-in that came back from its provider, an OAuth code, the state of a connector's sign-in.
