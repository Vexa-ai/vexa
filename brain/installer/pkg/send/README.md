# send

One request to the brain, and its answer in words.

## Why it exists

An install that a person has looked at must do what was looked at: `try` prints a digest, and `install --digest` writes that or nothing.
Without a digest nobody has looked, and the whole judgment is the brain's own, made in the transaction that writes. So an install is one
request, and it is written by that request or not at all. It names every kind of change but misfits: records people have that do not fit.
The brain stops at them when one would be marked, or when anything would change and more than a tenth of a kind's records do not fit;
those that an erase left and that nobody may change count in that tenth.

Only an install that the brain refused so, or for something in its way, goes on: it looks and says all of it. With anything in the way, or
with a kind past that tenth that `--accept-misfits` does not name, it ends there and nothing is written. Otherwise it writes what it has
just looked at, by digest.

```
look          {"releases": [...], "dry_run": true}                                  ->  what would change     digest 41c0...
write         {"releases": [...], "digest": "41c0...", "request_id": "..."}         ->  written, or refused: changed_since
write_only    {"releases": [...], "only": ["new", "changed"], "request_id": "..."}  ->  written in one call, or refused: not_only_these
```

`releases` holds packages as they should be, in the order they come into force, all in one transaction. The answer says what changes,
who starts or stops seeing or changing something, which records people already have that a new kind does not fit, and what is in the
way. With anything in the way, nothing can be written.

With `--at <group>` each of the three also carries `at`, the group's id, and the brain takes them only from the person who made it. Its
answer may then name automations that do not run at a group, each with why.

An answer that never came says nothing about what happened. Then the same write is sent once more under the same `request_id`: the brain
does it once for one id, and answers again what it did. When that brings no answer, or a refusal, the look is repeated: nothing left to do
means it was written, and records that still have a stage to move prove neither.

Everything one run asks is asked by one person: the token is read once, and renewed only while the same sign-in is kept. It goes to the
brain's own address alone, so no redirect is followed. Whatever is shown passes `plain.py`, since a name or a sentence may come from
anybody.

An install reads the releases in force, which are large and seldom change. So the text of each is kept in a folder of this account, one
for each brain and person (`$VEXA_PKG_COPIES`, else `~/.cache/pkg`). In every run the brain is first asked which revision each record is
at; a copy of that very revision is used, and everything else is brought. With no copies, old ones or damaged ones an install reads the
same, only slower. The folder may be removed at any time.

## The tree

```
send/
  request.py     look, then write by digest; or write at once if only the named kinds of change happen
  say.py         the answer in words, each refusal with its next step; the install log
  names.py       the people, groups and records an answer speaks of, by name: it holds their ids
  warn.py        what follows from a release that a line with a key does not show
  plain.py       what is printed, in characters that print
  ports.py       what is needed from outside: a brain, a browser
  http.py        the brain over HTTP: its answers, its refusals, and when to ask again
  sign_in.py     a new sign-in through the browser, and the renewal of the kept one
  copies.py      copies of records already read, so that a large one is not brought twice
  stored.py      the kept sign-ins, one file for each brain, and which brain is meant
  address.py     which addresses a token may go to: that brain's own, over https or on this machine
  transport.py   one HTTP request, bounded in time and in size
  fakes.py       a stand-in browser (the stand-in brain is shared: ../../doubles/)
```
