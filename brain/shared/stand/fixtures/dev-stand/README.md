# core/seed · global, the operator's group, the default setup, the panel (slices b and c of the working version)

> **20 Nov 2026, later:** superseded in part. The operator's nodes now live as files in `packages/` and land through `stand-seed/load.py`
> (packages/README.md); `pages/` is gone, the real templates replace the Person/Company/Document/Post stand-ins (docs/real-panel.md),
> and `seed.py` only lands the three dev people. The sections below describe the earlier slices.

`seed.py <out.json>` lands everything through brain-api as the operator; no owner connection. `seed.py --frame <out.json>` re-lands `pages/frame.html` onto the existing frame node, as an ordinary edit at the revision it read.

## Who the operator is: a stand-in

The operator is the fixture core-company's `root`, who created "all" when the fixture loaded. Nothing in the API can create the first admin or "all": that is the install's job (the open question in `core/sql/records/tables.sql`). **Bootstrap here = load core-company.** Once that is answered, the install creates "all" and the admin, and `seed.py` runs unchanged as that admin.

## What global is here: data, no evaluator

Global is stored as nodes: a collection `global` shared with "all", and one `GlobalDeclaration` node per floor (F1 to F10) and per default, each `in` that collection. "Under all" means "in a collection "all" may see": the core refuses `in` or `member` into "all" itself. No rule evaluator reads these nodes (that is spike B2, planned). Each node carries `enforced_today`, and this table is the same:

| Key | Declares | Enforced today |
|---|---|---|
| F1 | Anyone identity vouches for may come in | Partly: a valid signed statement may create its own person node. No sign-up rule |
| F2 | Any signed person may make a group, and is its admin | Yes, by mechanism: anyone may create a node and holds `change` on it |
| F3 | A new node is its owner's only | Yes, by mechanism: a new node has only its creator's `change` |
| F4 | Sharing with "all" by a person's own press; the holder's take-down | No: any `change` holder may grant "all" `see`; no press, no take-down |
| F5 | One global holder; a group's admin lands setups, by press | Partly: only `change` holders may edit these nodes. No landing, no press |
| F6 | Acts that need a person's press | No: `sign` is not built |
| F7 | Agents | No: no agent kind |
| F8 | Limits on the shared machine | No: the gate exists (core/sql/work/limits.sql), nothing declares these meters |
| F9 | A gate: which acts, which node answers | Mechanism only: no act is gated yet |
| F10 | Erasure reaches backups in 30 days | No: `erase` is built, but nothing here shows that it reaches backups |
| Defaults | Joining, reach inside a group, sharing out, leaver, setups by members, collection depth 1, frozen items, loop limits | Reach inside a group: yes, by mechanism. Collection depth: the setting exists (owner-written), left unlimited on this stand. The rest: no |

## The operator's group and the default setup

- `Operator`: a group node. It sees itself; its creator (the operator) holds `change` (written by the database); the operator is a member (it may change both ends).
- `Starter`: a `Setup` node, `change` for the operator's group, `see` for "all". Its body names what it declares (`kinds`, `pins`) as data only: nothing lands or enforces it.
- **Taking it** is one batch by the taker (the panel's "Take the starter setup"): a home group of their own (sees itself, they are a member) and a copy of the setup with `origin: {id, rev}`, seen by the home group. A copy at a version, as revision 2 says; the origin changing later changes nothing for the taker. No join is needed: the taker makes the group.

## The panel (slice c)

- Bytes live in the node body for now (no file store): a body `{"content_type": …, "content": …}` is served as that by `GET /v1/bytes/<node>`; any other body as text/plain.
- `kit`, `Person`, `Company`, `Card`, `Document`, `Post` templates are `Template` nodes (`change` for the operator's group, `see` for "all"); `TemplateIndex` maps a kind to its template; the `Frame` node is the panel, served at `/`.
- **The templates are minimal stand-ins, not copies.** The brain's `template:page/*` bodies are about 37 KB each and the brain's object read cuts at 32 KB, so they could not be copied whole; they also read the old brain API's field shapes (fields, typed links, timelines) that this core does not have. Cut: timelines, typed relation panels, stage tracks, logos, tabs. Kept: the kit's colour tokens (light and dark), title, body text, facts, who it is shared with.
- **The three frame gaps of brain:card/d2756bc7a1ea, closed this way:** (1) a page reads a node's body: the frame hands the page the whole node (`vxPage.node`: body, rev, facts, grants), and a page may ask for another node with `vxPage.get(id)` (postMessage; the frame answers read-only with the caller's rights). (2) The template is picked by kind: `kind` is a field of the node's body JSON (`{"kind": "Document", …}`), since the core has no kind column; unknown or plain-text bodies fall back to Document. (3) A page is told which node it is: `vxPage.id`.
- **The seam (B12):** every page runs in `<iframe sandbox="allow-scripts">` via srcdoc, an opaque origin, so it cannot read the frame's sessionStorage (the token) or call the API as the caller. This is stricter than asked: operator-written templates are sandboxed too. `/v1/bytes/*` is also served with `Content-Security-Policy: sandbox allow-scripts`, so a page opened directly gets the same opaque origin. Only `/` serves the frame unsandboxed.

## The panel close to the real one (`seed.py --pages`, 20 Nov)

`seed.py --pages results/seed.json` re-lands, idempotently and as ordinary edits by the operator at the revision read: the kit, the five kind templates, three view templates (`Home`, `List`, `NotBuilt`), one `NavEntry` node per sidebar entry, a `Sidebar` node, the template index and the frame. New node ids are kept in the seed file (`views`, `nav`, `panel`). A fresh stand: `seed.py results/seed.json`, then `--tools`, then `--pages`.

- **Kit:** part 1 is `kit:page/v1` from the brain (its CSS and pieces; timeline, tabs and kinds left out, nothing draws them yet). Part 2 adds the frame's light/dark override and readers of `vxPage` (`vx.get`, `vx.space`, `vx.open`, links, facts, grants cards).
- **Sidebar as data:** the index names the `Sidebar` node (brand, search placeholder, `home`, `entries`, `after`, all `see` for "all"). Each `NavEntry` names its view template and the node it draws it on (`$me` = the signed-in person; none = the entry itself). Home → `Home` on `$me`; People, Companies → `List` of that kind; New meeting, Research, Calls, Emails, Blockers, Shared by you → `NotBuilt` with why and what is planned. Meetings are another module; this core does not touch them.
- **Pins:** link kind 101 "pinned" from the person's own node to the page (adding and ending it needs `change` on the source, i.e. one's own node). Anyone who sees both the person node and the page sees the pin.
- **Lists:** the core has no list by kind. `List` filters the caller's own list (whoami's space: `core_list`, direct grants, 100 newest, bodies cut at 200 characters, so kind and name are read by pattern) in the page.
- **Search:** the frame calls `/v1/search` and draws the answer as it is (501, A8) with the `NotBuilt` view.
- **Frame:** sidebar, top bar (back, forward, pin, copy link `/#/node/<id>`, share), page area; mock sign-in as a small screen. Writes a page may not make stay in the frame: take the starter setup, new note, share, pin. Pages get `vxPage.{id, me, node, entry}`; messages `get`, `space` (whoami), `open`.
- **The real templates were not ported:** `template:page/*` read the old brain API's shapes (fields, typed links, timelines). Written fresh in the kit's look on this API's shapes.
