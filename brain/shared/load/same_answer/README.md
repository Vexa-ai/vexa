# The same answer

Asks an old and a new Brain the same questions and says every difference in what they answer or in who may see what.

    python run.py <old tree> <new tree>

A tree is the folder `brain` of a checkout. Give the same tree twice to check the kit itself: it must find no difference.
`--only database`, `api` or `installer` takes that one part from the new tree and the rest from the old one.

It needs PostgreSQL 17, its programs on the PATH or their folder in `PG_BIN`, and the Python packages of `core/api/requirements.txt`.
It starts its own servers on free ports and removes them.

## What it compares

- reads: find, read, walk and history, asked by nine people with different rights
- who sees what: every person against every made record, and whether they may change it
- tools: the list each person is offered, and what a call answers
- writes and refusals: allowed, forbidden and malformed ones, with the status and the reason
- doors: every address of the contract, asked by nobody, by a person and by the operator
- installs: the first, one package more, nothing changed, one package changed
- the tables at the end

All data is invented. Times of now, new ids and page cursors differ from run to run, so `same.py` takes them out first.

## What it says

Differences come in three groups: `access` (someone sees or may do something else), `answer`, and `words` (only the text of a message).
A difference that is meant goes into a file for `--meant`, as `{"start of a question": "why"}`. The run ends with 0 when no other is left.

It compares answers, not speed. The times it prints are for finding a stuck step.
