# Gates

Each file is one check that needs no database and says at its top what it refuses. Run one from `brain/`, for example
`shared/checks/gates/seal check`.

`seal` guards the core, the broker and their contracts; `sqlguard` a schema change without a step; `coremin`, `codegate` and
`pkgkeys` what the core may name and run; `contractgoldens` and `contractcode` the contracts against their examples and the code;
`quality` the counts of lint, type and complexity findings, which only go down; `redrule` the list of tests known to be red.
`schemadigest` prints the digest of a database's schema, and the `.py` files are helpers of the others.
