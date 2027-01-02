# page

What a **Package** adds to the **Panel**, and where an address in a page may lead. Version 2.

- **Concern:** what a **Package** adds to the **Panel**.
- **Without it:** the **Panel** would have to know each **Package** by name to show what is of it.
- **With the others:** [`installer/pages`](../../../installer/pages/README.md) writes all this, and refuses what does not fit with the file and the line. The **Panel** reads it.
- **Tried alone:** each example is held against its form by `shared/checks/examples`. `installer` runs them too. The **Panel** does not stand here, so nothing here tries that side, and nothing stands in for it.

## Boris's books stand in Anna's menu

Boris writes a **Package** with books. The **Panel** is another **Package**, written by somebody who never heard of books:

```
1  Boris writes the list of all books, in HTML            «Books», with the columns name and author
2  the installer keeps the text as it is, and writes      page.schema.json, the form `menu_line`
   beside it a line for the menu: what it is called,
   and which list it opens
3  Anna opens the Brain: the panel asks for all lines     it draws «Books», without knowing what a book is
4  Anna presses it, and the list opens
```

Were the line to call its **Kind** by another word than the **Panel** reads, Anna would press «Books» and nothing would happen.

Boris wants the cover of each book too, from the site of a shop. A browser fetches a picture by itself, so the shop would learn who looks at which book. The installer refuses it: `golden/address.json`.

## The files

- [page.schema.json](page.schema.json): **the forms**.
- [addresses.json](addresses.json): **which words of a tag are addresses**, and whether a browser fetches them by itself or a person presses them.
- [golden/page.json](golden/page.json): **what is added**, taken and refused.
- [golden/address.json](golden/address.json): **addresses**, and whether each may stand in a page.

## What always holds

- **Nobody else learns what is looked at.** What a browser fetches by itself lies on this site. An address of somebody else stands only where a person presses, with `https://`, and takes no value of ours along.
- An address that stands in a **Node** no installer sees. There the server tells the browser to load nothing from elsewhere.
- A tag that takes an address in a new word gets its line in `addresses.json` first. Without it nobody looks at that address.
- A page names a **Link** as its **Package** does, `About`. Beside the text stands the name by which the core knows it, `about`.

## Doors

Each stands in the `part` of a **Contribution**, whose `slot` says where it goes:

| Form in page.schema.json | `slot` | What it is |
|---|---|---|
| `menu_line` | `menu` | a line of the menu, and the list it opens |
| `page_part` | `section` | what a **Package** adds to the page of another's **Kind**, `on` `type:<Kind>`, or to a page of the **Panel** itself, `on` `page:start` |

A file that begins with any other tag goes into the slot of that name: `<shell-piece name="article" opens="Article">` into `piece`. Its `part` holds the words of the tag, and in `html` the file as it is. What it may say is
between the **Package** that writes it and the one that draws it, and stands in no contract.

The form `address` is a question to the installer, for no form can answer it: may this address stand in a page?
