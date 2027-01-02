# package

What the `installer` sends when a **Package** is put in, and what the **Brain** answers.

- **Concern:** what is said at an install.
- **Without it:** an installer and a **Brain** of different age would misunderstand each other just where everything a **Package** brings is written.
- **With the others:** `installer` asks. The API takes it, and `core/sql/packages` compares it with what stands and writes it.
- **Tried alone:** each example is held against its form by `shared/checks/examples`. The tests of the `installer` answer it with them, and so does the stand-in **Brain** of [`shared/stand`](../../stand/README.md).
  What really answers is tried whole, from the address to the rows of a real database, by [one test](../../../core/sql/packages/install/tests/test_contract_package.py).

## Anna puts Notes into Acme

Anna keeps Acme. Anna has the files of the **Package** Notes, and the `installer` asks three times, each time at `POST /v1/install`:

```
1  what is in force?      Notes stands on Base. Base is there, version 2.1.0; Notes is not              in_force
2  what would change?     two new Nodes, and everybody in Acme sees them. This difference has a number     try_only
3  put it in              that very difference. It waits, for the installer may not decide it              seen
4  Anna opens the page the answer names, sees the same difference, and says yes
5  the same request again: it is written, all of it at once
```

Had somebody else installed something between 2 and 4, the difference would be another one, and the answer is `changed_since`, with the new one. So nobody says yes to something they have not seen.

## The files

- [package.schema.json](package.schema.json): **the forms**: the request, the answer, and what they are made of.
- [golden/asked.json](golden/asked.json): **questions with their answers**, among them each no.
- [golden/request.json](golden/request.json): **requests that nobody may send**.
- [golden/says.json](golden/says.json): **what a Kind, a Link, a declaration and a Setting may say, and how a time is written**, taken and refused.

## What always holds

- All that comes in one request goes in, or nothing does and the answer says what is in the way.
- What waits for a yes is bound to the number of the difference, and with it to the **Group**, the decisions and the **Account** that asked. The page shows that very difference and writes that very request.
- The key of the `installer` opens this one address. So all it needs is asked here.
- A **Package** is data. A **Node** the core writes itself, about the install, is refused when it comes in a request.

## Doors

| Question | The request has | The answer has | Who may ask |
|---|---|---|---|
| **What is in force?** | `in_force` and no `packages` | `in_force` | a **Keeper** of the **Group**, by any key that opens this address |
| **What would change?** | `packages`, `try_only` | the difference, with its number `seen` | the same |
| **Put it in** | `packages`, `seen` or `only_these` | the difference, written | a browser. By a machine key and by the installer's: only with `seen`, and it waits for the yes |

In `asked.json` `asks` has `request`, `who` (with which key), and `given`, what was before: `packages` that went in before; `said`, what the person did on the confirm page, `no`, or `nothing` until it was too late; `another_runs`,
somebody else installs right now. `answers` has `status` and `body`. `"?"` stands for whatever is there; as `seen` of a request it is the number the look gives.

### What is in force, and the yes

A **Package** can only be read beside those it stands on, so this is asked first: `"in_force": ["Notes", "Base"]`, those that come and those they stand on.

```json
{"in_force": {"Base": {"version": "2.1.0", "group": "all", "uses": {}, "gone": false,
                       "source": {"files_sha256": "…", "installer": "…"},
                       "files": {"package.py": "…"}}}}
```

It holds each of them, and those that these stand on, on and on. For each: the one in force at this **Group**, else at the nearest **Group** above. One that was never installed is left out. One that was taken away
here and is in force nowhere above has `gone` true, its last `version`, and no `files`. One that the move of an older Brain brought has neither `source` nor `files` until it is installed anew. `last` is there when this very **Group** had another number last than `version`: numbers go on from it.
`files` is what was sent with it, word for word. A Keeper of a **Group** gets it also for what stands at a **Group** above: whoever has a **Package** may read it.

**The yes.** With the installer's key a request with `seen` is answered `202` and `{"seen", "waits": id, "confirm": address}`, and nothing is written. The same request, with the same `request_id`, is then answered so:

| | |
|---|---|
| nobody pressed yet | `202`, the same |
| the person said yes | `200` and the difference, written |
| the person said no | `403` `said_no` |
| nobody pressed in time | `410` `too_late` |
| it is another difference by now | `409` `changed_since`, with the new one under `answer` |

### The request

```json
{"packages": [{"name": "Notes", "version": "1.2.0", "uses": {"Base": "^2.0"},
               "rules": ["A memo is one page at most."],
               "source": {"files_sha256": "…", "installer": "…"},
               "files": {"package.py": "…"},
               "nodes": [{"name": "group:notes/writers", "body": {"kind": "Group", "name": "Writers"},
                          "rights": [{"right": "change", "who": "@identity:automations:notes"}]},
                         {"name": "collection:notes/memos", "body": {"kind": "Collection", "name": "Memos"},
                          "links": [{"kind": "in", "to": "@setup"}, {"kind": "lies_in", "to": "@seed:group:notes/writers"}]}]},
              {"name": "Lists", "version": "1.4.1", "back_to": "1.3.0"},
              {"name": "Old"}],
 "group": "all",
 "try_only": true,
 "request_id": "…"}
```

| Field | Says |
|---|---|
| `packages` | One with `nodes` is put in. One with `back_to` is that earlier version under this number: the **Brain** takes its **Nodes**, `uses` and `files` itself. One with neither is taken out |
| `rules` | What an agent is told beside the **Tools** of this **Package**. The core writes it into the **Setup** |
| `group` | The id of a **Group**, or `all`. The API turns `all` into its id |
| one of `try_only`, `seen`, `only_these` | `true`: only look. The number of the difference that was looked at. The sorts of change that may go in without a look: `new`, `changed`, `gone`, `back`, `gains`, `loses`, `misfits`. Other `rules` or `uses` are `changed` too |
| `decided` | `{Package: {Kind: {"do": "stay" \| "move" \| "go", "nodes": n, "days": n}}}`: what becomes of the **Nodes** left behind. `days` goes with `go` alone |
| `request_id` | A uuid. The same one is written once, and answered again |

Those that others stand on come first. A name that passes from one **Package** to another in the same request passes in whatever order they stand.

A **Node** has a `name` and a `body`, and may have:

| Field | Says |
|---|---|
| `links` | `[{"kind": k, "to": who or what}]`. `k` is `in`, `lies_in`, which leads to a **Group** of the same **Package**, or the name of any link that is declared |
| `rights` | On a **Group** alone: `[{"right": "see" \| "change", "who": who}]`, where `who` is an **Identity** of the same **Package** |
| `literal` | The body is taken letter by letter, and no name in it becomes an id |

**How a name is marked,** in a body, in `to` and in `who`. The core puts the id there:

| Mark | Means |
|---|---|
| `@seed:<name>` | The **Node** of that name, in the names of whoever installs |
| `@identity:automations:<package>` | The **Account** as which the **Automations** of that **Package** act |
| `@setup` | The **Setup** of this **Package** at this **Group**. In `to` of an `in` only |
| `@broker` | The **Account** of the **Broker**. In a body only |

A **Node** that is linked neither to `@setup` nor to a **Collection** is filed nowhere, and the core does not guess. A declaration is a **Node** like the others, named `declaration:<folder>/<key>` and filed in `@setup`.

The way a time is written has one too, `time`: a field that says `day`, `moment` or `any` holds no other text.

Four bodies have a form here, for the installer asks it with the file and the line, and the database refuses the same: `kind_says`, what a **Kind** says beside its fields; `link_kind`, the number and the name of a **Link**; `declaration`, each key and its value; and `setting`, what people may set. That a field, a stage,
a **Tool** or a **Group** named there is really there, no form can say: both sides look. No **Package** brings a **Kind** of [kinds.json](../api/kinds.json).

The core writes the **Nodes** about the install itself: what is installed, which version it was, and the **Setup**, with the names of all the **Package** brings. No **Node** says the number of its version.

All of it stands in the **Group** where the **Package** is installed, and whoever is in that **Group** sees it. A **Group** it brings is closed: only its own **Automations** have a **Right** there, and what
they work with lies there too. Whoever keeps the one where it is installed limits the **Package** there, and reads no more by it than before. A **Connection** comes at `all` only.

### The answer

| Field | Says |
|---|---|
| `seen` | The number of exactly this: the request with its files, `group` and `decided`, the **Account** that asked, and the difference |
| `says` | `[{package, change: new \| changed \| back, now: [text], no_more: [text]}]`: what a **Package** itself says otherwise than before: its `rules` and its `uses` |
| `changes` | `[{package, node, kind, name, said, change: new \| changed \| gone \| back, text, linked}]`. `text`: the text of a changed one is another. Without it, it only lies elsewhere or is tied to something else. `linked`: how many living **Nodes** of others are tied to one that goes, when there are any. Whose they are is not said |
| `contents` | `[{package, node, name, said, now: [text], no_more: [text], code: {come, go}}]`: what a yes hangs on, in those that come or whose text changes. Of a **Connection**: its host, its permissions, its calls. Of a **Tool** and an **Automation**: what it asks outside, by whose key, and what it sends. `code`: how many lines of a page, a script or a file come and go |
| `access` | `[{who, who_said, may, node, kind, name, said, moves: gains \| loses}]` |
| `in_the_way` | `[{package, what, name, why}]`: with any of these nothing is written |
| `fit` | `[{kind, nodes, misfits, why}]`: how many **Nodes** of a **Kind** there are, how many do not fit its new form, and what one of them misses. Here and in `turns`, `goes`, `left`, `linked` and `used_below` only what the asker sees is counted; there may be others |
| `later`, `takes_away`, `turns`, `goes`, `left`, `by` | As [core/sql/packages/install](../../../core/sql/packages/install/README.md) says them, and there stand the words of `what` too |
| `do_not_run`, `used_below` | `[{package, node, name, why}]`: **Automations** that do not run at this **Group**. `[{package, packages: n}]`: how many **Packages** below still use what goes |

`node` and `who` are ids. `name` is there when the request has the **Node**. `said` is what it is called, when the asker may see it. So the installer never has to ask who or what is meant.

### The refusals

`{"reason", "error"}`, as every refusal of the API, and nothing is written.

| Status | `reason` |
|---|---|
| 400 | `invalid`: not this form, or a **Node** the core writes itself |
| 401 | `sign_in`: no key, or it has ended |
| 403 | `not_allowed`: no Keeper of this **Group**, or a key that may not. `sign_in_again`: for `all`. `said_no` |
| 404 | `not_found`: no such **Group**, **Package** or version |
| 409 | `in_the_way`, `changed_since`, `not_only_these`, each with the difference under `answer`. `request_reused`: this `request_id` was another request |
| 410 | `not_kept`: only the head of that version is left. `too_late` |
| 413 | `too_big` |
| 422 | `could_not_work`: a text of the language that cannot run. `not_safe`: HTML that is not. `name` says of which **Node**, `wrong` where and why |
| 500 | `fault`: of ours |
| 503 | `another_runs`, `busy`, `away`: ask again; `full`: once there is room |
