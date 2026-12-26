# Seals

The recorded state the checks compare with, written by [`../gates/seal`](../gates/seal) and never by hand. The lists a person keeps lie
in [`../settings/`](../settings/README.md).

| File | What it records |
|---|---|
| `contracts.seal.json` | the digests of the Brain's seals and contracts: a change of any shows here |
| `core.seal.json`, `broker.seal.json` | the sha256 of every file of the core and of the broker |
| `schema.seal.json` | the shape of the Brain's database, which a check compares with a new one |
| `words.json` | how often each product word stands in the core, file by file, so that a new one shows |
