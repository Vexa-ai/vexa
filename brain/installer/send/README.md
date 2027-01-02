# send

The way to the **Brain**: one request, and its answer in plain words.

- **Concern:** the way of one request to the **Brain** and back.
- **Without it:** what was made would stay on Carl's machine, or be sent without Anna having seen what it changes.
- **With the others:** the command and [install.py](../install.py) call it; it reads no folder and knows no word of a **Package**. What it sends has the form of [package](../../shared/contracts/package/README.md).
- **Tried alone:** [its test](../tests/test_send.py) puts small ones in the place of the **Brain**: one that loses its answer, one that names another address. The browser and a real sign-in are not tried there.

## Anna's request

Anna has said `install notes`. Its **Nodes** are ready:

```
1  Anna says yes in the browser      a key comes back that only looks. It lies in a file that nobody else here may read     sign_in.py
2  what would change?                one request with all of it. The Brain writes nothing                                   bundle.py, brain.py
3  Anna reads the answer             «+ Notes: "Memo" (kind:Memo)», a line for each thing                                  say.py
4  Anna says `--seen <number>`       the same request, now with a number of its own                                         bundle.py
5  the Brain asks Anna once more     on its own page, in the browser. The command waits a quarter of an hour                brain.py
```

The line breaks after step 4, and no answer comes. Was it written? The request goes out again under the same number, and the **Brain** does what has that number once and answers it again.
If still no answer comes, Anna is told that nobody knows, and to look.

## The files

- [sign_in.py](sign_in.py): **the key**: the person says yes in the browser, and it is kept on this machine. Read this and the next one with care.
- [http.py](http.py): **how a request goes out**, and that a key goes to no address but the one it is for.
- [bundle.py](bundle.py): what one request says.
- [brain.py](brain.py): sends it, asks again when the **Brain** is busy, and waits for a yes.
- [say.py](say.py): the answer in plain words, and what one can do next.
- [order.py](order.py): which **Package** goes before which.

## What always holds

- **The key of a sign-in only looks.** It lives an hour and nothing renews it. To write, the person says yes on the **Brain**'s own page.
- **A key goes to one address.** An answer that sends elsewhere is not followed, and a sign-in that names another place is refused. Without `https` only to this machine, or with `--inside` to one in the **Brain**'s own network.
- A file with a key that others on this machine may read is not used.
- An answer has an end: in time, and in size.
- What somebody else wrote is shown with every sign that does not print written out: it could turn the line round, or hide a part of it.

## Doors

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `send` in brain.py | `asked: dict, brain, key: str \| Callable[[], str], seconds: int = 330` | `Answer` | `not_sent`, `no_answer`, `too_big`, and every reason of the **Brain** as it came |
| `wait_for_yes` in brain.py | `asked, answer: Answer, brain, key, seconds: int = 900` | `Answer`: with `confirm` still in it when nobody pressed in that time | as `send`; `said_no`, `too_late`, `changed_since` |
| `in_force` in brain.py | `names, brain, key, group: str = "all"` | `{name: {version, group, uses, gone, source, files}}`, of these and all they stand on | as `send` |
| `bundle` in bundle.py | `packages: list[dict], group: str = "all", seen: str = None, only_these: list[str] = (), decided: dict = None` | `dict`, the request. With `seen` or `only_these` it is a write and has a `request_id` | `miswritten` for both at once, and for a sort that is none of `SORTS` |
| `put_in`, `go_back`, `take_out` in bundle.py | `package: Package, nodes: list[dict]`; `name, version, to`; `name` | `dict`, one **Package** of a request | nothing |
| `writes` in bundle.py | `asked: dict` | `bool`: whether this request may write | nothing |
| `by_use`, `all_under` in order.py | `uses: dict[str, list[str]]`; `name, uses` | the names, each after those it stands on; all that one stands on | `circle` |
| `sign_in` in sign_in.py | `address: str` | `str`, the address the key is kept for | `not_sent`, `said_no` |
| `kept_key`, `key_in` in sign_in.py | `address: str`; `path: str` | the key of the last sign-in; the key in a file | `not_sent`: none, or it has ended; or others may read the file |
| `keep`, `file_of` in sign_in.py | `address, key, until`; `address` | writes the key into its file; that file | nothing |
| `say`, `plain` in say.py | `answer: Answer \| Refused`; `text` | `list[str]`, one line each; the text with signs that print | nothing |

`asked` is the request of [shared/contracts/package](../../shared/contracts/package/README.md), and an `Answer` holds the parts of the answer there, each empty when it did not come. A part that is not known here stands
in `more`, and is shown as it came.

`brain` is anything with `ask(method, path, body=None, key=None, headers=None, seconds=30) -> Reply(status, headers, body)`: `Brain(address, inside=False)` in http.py, or the one in memory of
[shared/stand](../../shared/stand/README.md). Two things are asked of it: `POST /v1/install`, and in sign_in.py the addresses where a program signs in.
