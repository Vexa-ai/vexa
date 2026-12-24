# Gates

One file for one thing that must hold and that no part can see by itself. Each needs no database, says at its top what it refuses and
runs alone from `brain/`, for example `shared/checks/gates/seal check`.

| Gate | What must hold |
|---|---|
| `seal` | every byte of the core, the broker and their contracts is the reviewed one; the API serves what its contract says; no new product word in the core |
| `contractgoldens` | every example of a contract gets the verdict it names |
| `contractcode` | the contracts of the database's functions and records say what `core/sql` does |
| `codegate` | the core runs no code that did not come in its image |
| `coremin` | the core names no package, no package's kind and no product |
| `pkgkeys` | the core reads no record by a fixed key that a package may write |
| `schema_steps.sh` | `core/sql` changed only with a step that takes a running brain there |
| `quality` | the counts of lint, type, security and complexity findings, and of the comments that silence one, only fall |

Helpers: `redrule` judges a test that is known to fail; `schema.py` prints the digest of a running database's schema, which `imagecheck.sh` and
`seal check-schema` compare with the seal; `livepkgs.py` compiles the packages named in `PKG_PACKAGES` for the gates that read them;
`goldens.py` turns the
documented calls of the API into the golden answers of `api.v1`.

`seal`, `codegate` and `coremin` are called by path from the image and the core's own tests, so they keep their names.
