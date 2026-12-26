# shell · what people see

Draws everything from what installed packages declare. It declares the components a page
may name, in Python; the compiler writes them out as the JSON the panel reads. A component is added when a package's View needs
it, never ahead.

| Path | What |
|---|---|
| `package.py` | what the Shell is, and the sections it is split into |
| `views/` | the components a page may name (about 60), the Shell's words (`words.py`), colours (`colors.py`) and sidebar entries |
| `models/` | its two Types, PanelPresence and Contribution |
| `ui/` | the panel's code that reads the brain; start at `ui/host.html` |
| `tests/` | its tests |
| `tools/` | the catalog generator, run by hand and not in `files` (`pin.py` is the package's own: the sidebar and panel tools) |

Some of what the Shell declares serves packages that are not in this repository, and is unused on an install without them: the
components Sourced, Checklist, Progress, Figures, Concerns and Nextsteps, and the sidebar's Spaces heading, under which the
Shell's own Waiting and Shared stand.
