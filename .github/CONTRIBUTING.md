# Contributing to Vexa

Bug reports, ideas, docs and code are all welcome. Questions go to
[Discord](https://discord.gg/Ga9duGkVz9), security reports to [SECURITY.md](SECURITY.md).

**Before you code, open an issue.** Say what the problem is, how you propose to solve it and how you will
validate it, and we agree on that there. A pull request that follows the agreement is easy to merge.

## Report or suggest

[Open an issue](https://github.com/Vexa-ai/vexa/issues/new/choose): a bug or a feature. Say what you were
trying to do. If a meeting is involved, give its id and platform.

## Change something

1. **A small fix needs no issue.** For anything larger, open one or comment on it first, so that we agree on
   the direction before you write the code. Issues labelled
   [`good first issue`](https://github.com/Vexa-ai/vexa/labels/good%20first%20issue) are a good start.
2. **Set up** Node 22, [pnpm](https://pnpm.io/installation) and
   [uv](https://docs.astral.sh/uv/getting-started/installation/), then run `pnpm install`. To run the
   product, see [the quickstart](https://docs.vexa.ai/quickstart).
3. **Make the change**, with a test that fails without it. When users will notice it, update the page under
   `shared/docs/docs/` and add a line to [the changelog](../shared/docs/changelog.d/README.md).
4. **Check it**: `node shared/checks/fast.mjs` takes a few seconds and is what your pull request waits for.
   Run the tests of the package you touched too (`uv run pytest -q` or `pnpm test` in its folder).
5. **Open a pull request** that says what it does and why, and how you checked it. The `fast` check must be
   green. The full test suites and the security scans run beside it; if one goes red because of your change,
   please fix that too. A maintainer reviews it and merges.

New dependencies must be under a permissive licence such as MIT, BSD or Apache-2.0; the check says so if one
is not. Where things go in the tree is in [the code guide](https://docs.vexa.ai/governance/architecture).

## Signing off

Every commit carries a `Signed-off-by` line with its author's name and email. By adding it you certify the
[Developer Certificate of Origin](https://developercertificate.org/): the work is yours to give under
[Apache-2.0](../LICENSE). If your employer or a client owns it, get their permission first. There is no other
agreement to sign.

```bash
git commit --signoff
```

Forgot it, and have not pushed yet? `git rebase --signoff origin/main` adds it to every commit of your branch.
Already pushed? Add an empty signed-off commit with one line like this for each commit that lacks it, as that
commit's author:

```
I, Your Name <you@example.com>, hereby add my Signed-off-by to this commit: <full commit id>
```

Nobody can sign off for someone else.

## Working with a coding agent

Fine, and you answer for the result. Point it at [AGENTS.md](../AGENTS.md). The sign-off is yours: let an
agent add it only when you have decided to give it.
