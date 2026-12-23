# Example packages

Three packages that turn an empty brain into something a person can open and use. They stand outside `core/brain`, as any
client does: the installer reads this folder and writes records through the brain's own API, and nothing in the brain imports
or names them.

| Folder | Package | What it holds |
| --- | --- | --- |
| `0_base` | Base 1.0.0 | the words packages share: links between records, who may see them, the record an install leaves |
| `1_shell` | Shell 2.0.0 | the page: sign-in, a sidebar from the installed packages, a list per kind, one page per record |
| `2_starter` | Starter 1.0.0 | meetings, people, companies and deals: their types, pages and tools |
| `tests` | | what is checked without a brain, and a stand that shows the page over invented records |

The number is the layer: a package uses only packages below it.

## Install

Give the installer this folder and the address of a brain you operate:

```bash
export PKG_PACKAGES="$PWD/packages-example" PYTHONPATH="$PWD/core/brain"
python3 -m pkg signin --brain https://brain.example.com
python3 -m pkg install --brain https://brain.example.com base shell starter
```

Then open the brain's address and sign in.

To write your own package, copy `2_starter` under a new name with a number above 1, change it and install it.
Its lists appear in the sidebar at the next load of the page.

## Check a change

```bash
python3 packages-example/tests/test_packages.py          # compile, install into a stand-in, shared read cases
node --test packages-example/1_shell/tests/read_test.mjs  # the page reads as the installer's reference does
python3 packages-example/tests/stand.py                   # the page over invented records, in your browser
```
