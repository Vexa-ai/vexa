# checks

One command says whether the whole tree is sound:

```
shared/checks/check          # the same as `make check`; a few seconds, nothing is started
shared/checks/check full     # and every suite, with the databases and stacks they start
```

It names everything that is wrong in one run. A pull request runs the same list (`.github/workflows/fast.yml`).

## Why it exists

A service's own tests lie in that service. Here is what no service can see alone: the rules every folder follows, what a
release is made of, and what the two systems say to each other.

## The tree

```
checks/
├── check, parts          the command, and what it runs, one line each
├── fast.mjs              reads `parts` and runs them
├── gates.mjs             every check by name: `node shared/checks/gates.mjs <name>`
├── batch-checks.mjs      runs many small check scripts in one process, for gates.mjs
├── parity.json           each fact that is written in several places, and where
├── tree/                 imports, copies, layout, the database: read from the files alone
├── words/                nothing internal and no credential in a public file
├── release/              the version, the images, licences, and what a release needs
├── across-systems/       the brain's calls to meetings, and meetings' webhooks to the brain
├── settings/             what the checks read: directions and exceptions, each with its reason
├── hooks/                the fast checks before a push
├── probe/                what the deployments' tests ask a running stack
└── tests/                the tests of gates.mjs; each folder has its own beside it
```

Seals are not here: a contract or a database is sealed in the system it belongs to, in
`meetings/shared/checks/seals/` and under `brain/shared/`.

## Which check holds which rule

| Rule | Held by |
|---|---|
| every top folder and every module has a README; a folder inside a module has one or is named in the module's; `tests` and what lies under it needs none | `gates.mjs readme` |
| a published contract has a schema and examples that fit it, and changes only with its seal | `gates.mjs schema`, `contract-version` |
| a fact or file written in several places is the same in all | `tree/parity.mjs` |
| the shared library says what the contracts' copies say | `tree/library_copies.py` |
| a package imports only what it declares or is allowed; no circle | `tree/import-graph.mjs`, `tree/isolation-py.mjs` |
| a call from one part to another goes through a declared door | `tree/domain-doors.mjs` |
| a service's settings are declared, and every deployment sets what is declared | `gates.mjs config-contract` |
| the database changes only with its seal, and a new column has its migration | `gates.mjs db-schema` |
| what a machine must have to run us is written down | `tree/host-demands.mjs` |
| nothing internal and no credential in a public file | `words/` |
| the brain keeps its own rules: contracts, names, folders, tests without a database | `gates.mjs brain-sealed`, which starts `brain/shared/checks/check` (in `full` and `gates.yml`) |
| the version is the same everywhere | `release/version.mjs`, `release/product-version.mjs` |
| no licence we may not ship | `gates.mjs licenses`, `release/python-licenses.mjs` |
| every commit is signed off | `release/dco-range.mjs` |
| the systems' calls to each other fit | `across-systems/brain-meetings.mjs` |

## Run and check it alone

```
shared/checks/check fast secrets                 # one part
node shared/checks/gates.mjs config-contract     # one check
node --test 'shared/checks/**/*.test.mjs'        # the checks' own tests
```
