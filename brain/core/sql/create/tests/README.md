# tests of create

Four things that must hold in a real database.

- [first_keeper.py](first_keeper.py): **a new Brain lets in its first Keeper**, who proves the address it was made for, and nobody else.
- [who_is_gone.py](who_is_gone.py): the database soon notices that a copy of the API is gone, and lets go of what it held.
- [brains_own_facts.py](brains_own_facts.py): **nobody writes in the Brain's own name** but the three functions named in `brains-own-facts.sql`.
- [test_contract_database.py](test_contract_database.py): **the API may call what the contract says** and nothing more, and each example of [`shared/contracts/database`](../../../../shared/contracts/database/README.md) is answered as it is written. Every **Fact** the Brain wrote meanwhile has the form of [`shared/contracts/fact`](../../../../shared/contracts/fact/README.md).

They run with all others by `core/tests/run`.
