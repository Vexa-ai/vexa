# Settings

What the gates read, apart from the hashes, which lie in [`../seals/`](../seals/README.md).

| File | Who reads it |
|---|---|
| `coremin.json` | `../gates/coremin`: words that must stand in the core although a package declares them too, each with its reason, and the leaks not cleaned yet, which may only fall |
| `quality.json` | `../gates/quality`: how many findings of each tool a file may have; written by `../gates/quality freeze`, which only lowers it |
| `quality.txt` | the pinned versions of the tools that `../gates/quality` runs |
| `red.json` | `../gates/redrule`: the core tests known to fail, each with its finding and owner, so that a new failure shows |

They are part of the core seal, so an edit shows in the seal's diff.
