# tests

Two stories in which people install, write and are refused, played on a real and empty PostgreSQL. A line that comes out otherwise is printed.

- [packages.txt](packages.txt): **what holds once a Package is installed**, for whom, and who writes what.
- [../install/tests/install.txt](../install/tests/install.txt): **a Package is looked at, put in, changed and taken out**.
- [test_kinds.py](test_kinds.py): **the Brain's own Kinds** are those of the contract. It needs no database.

[packages.py](packages.py) plays the first, [../install/tests/install.py](../install/tests/install.py) the second, by the tools of [shared/stand](../../../../shared/stand/README.md), on a server for trials: `python3 -m core.sql.packages.tests.packages`, from `brain/`.
The made-up **Packages** of both stand in [../install/tests/made_up.py](../install/tests/made_up.py). A new case is one more line in a story.
