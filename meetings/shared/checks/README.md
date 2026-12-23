# checks

What spans the meetings services and no other part of the repository.

| | |
|---|---|
| [`seals/`](seals/README.md) | the hashes of the contracts and of the database |
| [`eval/`](eval/) | real bots in a live meeting, scored against what was said, and tools that replay a recorded one |

The rules every folder follows (imports, layout, contracts, words) are checked once for the whole repository, in
[`shared/checks/`](../../../shared/checks/README.md). A service's own tests lie in that service.
