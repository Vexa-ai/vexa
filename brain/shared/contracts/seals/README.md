# seals

The marks of the contracts: one file, and for each folder of [contracts](../README.md) the sum of what stands in it.

- **Concern:** that no contract changes without somebody having meant it.
- **Without it:** one side could change what both agreed on, and nobody would be told.
- **With the others:** [`shared/checks/sealed`](../../checks/README.md) compares, and with `write` marks them anew. Nothing else reads it, and nobody writes it by hand.
- **Tried alone:** nothing here runs. [`shared/checks/tests`](../../checks/tests) changes a contract on a copy and sees that the check says so.
