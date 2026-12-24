# e2e-runner.v1 · an ask for an end-to-end test account

The broker asks a runner in the same cluster for a test account, and the runner answers, each by one object in one namespace.
Code: `broker/vexa_broker/e2e/runner.py`. The runner itself is in no folder of this repository.

| File | What is in it |
|---|---|
| `e2e-runner.schema.json` | `$defs`: `request`, the ConfigMap the broker makes; `answer`, the Secret the runner leaves |
| `golden/accept-*.json`, `golden/refuse-*.json` | bodies that must validate and that must not, checked by `brain/shared/checks/gates/contractgoldens` |

`broker/tests/test_contract_goldens.py` holds the broker to both: what it writes fits `request`, and it takes each answer as the
examples say.

- The request's name, its `id` and the answer's name carry the same 32 hex digits. The same ask made again meets 409, which is the same as made.
- The answer names the test person it is for; an answer for another person is refused.
- The broker reads an answer once and deletes it at once, before it checks it. The runner deletes any left after 10 minutes.
- Inside `data`, as in every Secret, the values are base64: `user_id` a number above zero, `key` 8 to 4096 printable characters
  with no space, `refused` a sentence for a person.
