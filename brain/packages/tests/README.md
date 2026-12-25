# Tests of the packages together

| File | What it proves |
|---|---|
| `test_packages.py` | Starter with Base and the Shell, and the seven that make a whole brain: they compile, install in order with nothing in the way and change nothing the second time; pages use only the components of the Shell; no brain needed |
| `test_as_shipped.py` | People, Meetings, Calls, Wiki and Jobs let nobody in but their own automations and name no record of a particular brain |
| `test_entry_ranks.py` | no two sidebar entries stand under one section at one rank, as the views' `under` and `rank` say them in plain values (installer/run_tests.py runs it) |
| `test_one_or_the_other.py` | People and Calls stand in the place of Starter: an install of both is refused, and nothing of it is written |
| `test_on_a_real_brain.py` | the commands of [`../README.md`](../README.md) as written, from a git clone and from a released copy without git; then every tool of Starter, and that nobody else sees what a person keeps |
| `agent.py` | the agent's side of it: a session over `/mcp`, with one person's token |
| `fresh_brain.py` | makes the brain for it: a PostgreSQL of its own on a free port of this machine, the core's install and its API. Everything stops and goes when the test ends |
| [`read_cases.json`](../../installer/pkg/tests/small/shell/tests/read_cases.json) | records and the readings expected of them: the page's reader and the server's are both tested on it |

The real brain needs PostgreSQL 16 or later: its programs on the `PATH`, or their folder in `PG_BIN`.
