# settings

What the checks read. An entry that is an exception says why; one whose reason is gone is removed.

| File | What it says |
|---|---|
| `.dependency-cruiser.cjs` | which part may import which (`gate:graph`) |
| `domain-doors.allow.json` | calls between parts that are open for now |
| `host-demands.json` | what a machine must have to run us |
| `internal-words.allow.json` | places that may match a shape of [`../words`](../words/README.md) |
| `moved-paths.json` | where a file of an earlier version went, when git's renames do not show it |
| `product-version.allow.json` | places that may write a version themselves |
| `secret-scan.allow.json` | lines that look like a credential and are none |
