# Example packages

Three packages that turn an empty brain into something a person can open and use. They stand beside the Core as any
client does: the installer reads this folder and writes records through the brain's own API, and nothing in the brain imports
or names them.

| Folder | Package | What it holds |
| --- | --- | --- |
| `0_base` | Base 1.0.0 | the words packages share: links between records, who may see them, the record an install leaves |
| `1_shell` | Shell 2.0.0 | the page: sign-in, a sidebar from the installed packages, a list per kind, one page per record |
| `2_starter` | Starter 1.0.0 | meetings, people, companies and deals: their types, pages and tools |
| `tests` | | what is checked without a brain, the install and every tool on a new one, and a stand that shows the page over invented records |

The number is the layer: a package uses only packages below it.

## Install

Installing is the operator's work, and a tool that signs in acts as an ordinary person, whoever signs in. So the installer is
given a token that names the operator: the id that the brain's own install printed, signed with the private half of the key pair
whose public half the brain runs with (`BRAIN_PUBKEY`). The brain holds what the packages need from the start; nothing else is
prepared.

Run this at the top of the repository, with the packages of `brain/core/api/requirements.txt` installed, `SIGNER_KEY` naming
the private key's file and `OPERATOR_ID` the operator's id:

```bash
export PKG_PACKAGES="$PWD/brain/packages" PYTHONPATH="$PWD/brain/installer"
export VEXA_PKG_BASE="$(git rev-parse HEAD)"               # in a git clone: the commit you checked out
(umask 077; python3 brain/core/api/testsigner.py issue "$SIGNER_KEY" "$OPERATOR_ID" > "$HOME/operator.token")
python3 -m pkg install --brain https://brain.example.com --token-file "$HOME/operator.token" base shell starter
```

The token is a credential and lasts an hour: delete the file when the install is done.

Then open the brain's address and sign in.

To write your own package, copy `2_starter` under a new name with a number above 1, change it and install it.
Its lists appear in the sidebar at the next load of the page.
In a released copy without git, a changed or added file is refused: copy the whole `packages` folder to a place outside the copy,
work there and point `PKG_PACKAGES` at it.

## Check a change

```bash
python3 brain/packages/tests/test_packages.py          # compile, install into a stand-in, shared read cases
node --test brain/packages/1_shell/tests/read_test.mjs  # the page reads as the installer's reference does
python3 brain/packages/tests/fresh_brain_test.py        # the install above on a new brain, then every tool; needs PostgreSQL
python3 brain/packages/tests/stand.py                   # the page over invented records, in your browser
```
