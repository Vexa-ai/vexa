# pages

How a **Package** is seen: each file in its folder `pages/` is a page in HTML, and goes where the tag says that it begins with.

- **Concern:** whether a page of a **Package** may be shown, and where.
- **Without it:** a misspelt name would leave an empty place on the page, and a picture from elsewhere would tell its site who reads what.
- **With the others:** it takes a **Package** as [read](../read/README.md) gives it, and asks [to_nodes](../to_nodes/README.md) which **Kinds**, **Links** and **Tools** there are. What it gives goes into a **Type** or a **Node** of its own.
  The form is [page](../../shared/contracts/page/README.md).
- **Tried alone:** its test gives it addresses and small pages of the made-up Notes, with no panel and no **Brain**. It cannot be tried without read and to_nodes: a page is judged by what its **Package** has.

## The page of a Memo

Carl writes `pages/memo.html`:

```html
<shell-page kind="Memo">
  <shell-read name="whom" link="About" kind="Person"></shell-read>
  <p>{line}</p>
  <p if="{whom.name}">About {whom.name}</p>
</shell-page>
```

```
1  where does it go?        it begins with <shell-page>: into the Type of the Memo                      package.py
2  is all there?            Memo has a `line`; there is a Link About, and something is read as `whom`     html_page.py
3  does it tell anybody?    no program, and no address of somebody else                                 html_page.py, address.py
4  it is kept as it is      the panel makes the page of it when Anna opens a Memo                       to_nodes/
```

Had Carl written `{lnie}`, Anna would find an empty place and not know why. So it is refused here, with the file and the line.

Had Carl put a picture from `https://away.example` into it, `away.example` would learn each time who opens which Memo. A browser fetches a picture by itself, so it must lie on this site. A link that Anna presses may
lead elsewhere, but takes no name or text of ours along.

## What a file may begin with

| It begins with | It is | It goes |
|---|---|---|
| `<shell-page kind="Memo">` | the page of a Memo | into its **Type** |
| `<shell-list-page kind="Memo" label="Memos" icon="note" rank="45" order="line">` | the list of all Memos | into its **Type**, and a line «Memos» into the menu |
| `<shell-page-part on="Deal Person" rank="10">` | what this **Package** adds to the pages of others | to the page of a Deal and of a Person |
| `<shell-page-part on="start" rank="10">` | the same on the page Set up, which the **Panel** itself has | to that page, `page:start`. What a `{value}` means there, only the panel knows |
| any other `<shell-…>`, such as `<shell-piece name="memo" opens="Memo">` | what only the **Package** that draws knows | under the word in its tag, here `piece`. Nothing in it is looked at here |

What does not stand in the **Type** is a **Node** of its own, a **Contribution**: it says where it goes, whose it is, and holds the text. So the panel finds what is added without knowing any **Package**, and neither of
two **Packages** needs the other: a part for a **Kind** that is not there waits for it.

## The files

- [package.py](package.py): **all pages of a Package together**. Begin here.
- [html_page.py](html_page.py): **one page**: is what it names there, and does nothing leave it. Read this one with care.
- [address.py](address.py): **where an address may lead**, and which ones a browser fetches by itself.
- [page_part.py](page_part.py): a part of the page of another **Package**'s **Kind**, or of the panel's own.

## What always holds

- **Nothing leaves the page.** No script, frame or form, no `on…`, no address in a style. What a browser fetches lies on this site and begins with `/`. For the tags of the panel
  [`addresses.json`](../../shared/contracts/page/addresses.json) says which words are addresses. A whole value may stand as one, `image="{person.image}"`: what it holds only the panel sees.
- A **Kind** has one page and one list, in the **Package** it is of. A part goes only on **Kinds** of others.
- Every **Kind**, **Link**, **Fact** and **Tool** a page names is of this **Package**, of one it uses, or of the **Brain** itself.
- On the page of a **Kind** `{x}` is a field, a retired one too (what was written in it still stands there), what a `<shell-read>` is named, or the `as` of an `each`. `written`, when it was written, stands wherever a field may.
- `<shell-text></shell-text>`, never `<shell-text/>`: a browser does not close the second, and all after it would lie inside.
- What else a tag may say only the panel knows. When a page cannot be drawn, the panel says so in its place.

## Doors

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `drawn` in package.py | `names: Names` of [to_nodes](../to_nodes/README.md) | `({Kind: what stands of its pages in its Type}, [Node])`: the **Nodes** are its **Contributions** | `miswritten` for what is not there or is said twice; `unsafe` for a program, or an address of somebody else |
| `strange_address` in address.py | `how: "fetched" or "pressed", text: str` | what is wrong with this address, or None. For the test of the contract | never |

In the **Type** stand `page_html`, `list_html` and `page_links`: `{"About": "about"}`, by which name the **Brain** knows each **Link** a page goes along; of a **Link** made of several of its own, the first.

A **Contribution** is `{"kind": "Contribution", "slot", "on", "package", "part"}`. `slot` is `menu`, `section` for a part of a page, or the word of the tag. `on` is the page it is about: `type:<Kind>`, or `page:<name>` of the panel's own. The forms of `part` stand in
[shared/contracts/page](../../shared/contracts/page/README.md). Whoever draws them takes only those that are `trusted`: anybody can write such a **Node** and share it.
