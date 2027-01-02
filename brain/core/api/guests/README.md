# guests

What somebody sees of a **Site** that was shared with them: the answers to its questions, and never a whole **Node**.

- **Concern:** a guest is given what the **Site** says, and nothing more.
- **Without it:** Anna could show something to Boris only by a **Right** to all of it, and nothing at all to somebody who does not sign in.
- **With the others:** which **Node** is in a **Site** it asks [the database](../../sql/reading/README.md). It reads **Nodes** and finds them by [nodes](../nodes/README.md), words and sound by
  [connections](../connections/README.md), and waits by [changes](../changes/README.md). [signin](../signin/README.md) counts how often one asks, and [keys](../keys/README.md) closes the key and the cookie. Only
  [server](../server/README.md) asks it, in `at_guests.py`.
- **Tried alone:** `python3 -m unittest core/api/guests/tests/test_*.py`, from the folder `brain`, with no database. The tests give the **Nodes** themselves, and more of each than was asked for, so what is left out was
  left out here. Which **Node** is in a **Site** only the database can say: [`site.py`](../../sql/reading/tests/site.py). `maker.py`, the key for the maker and the waiting have no test here.

For example, Anna made a portal for Globex and put in one deal and the category «How we work». Boris of Globex opens it by the link she sent.

1. `who.py` takes the key that came with the link and gives that browser a cookie for this one **Site**.
2. The page asks for `deals`. `answers.py` reads what that question is in Anna's **Site**: name and stage of these deals, no more.
3. The database looks with Anna's eyes, and only at what is in the **Site**: `core/sql/access/site.sql`. It finds the deal.
4. Name and stage go out. The price is in the deal too. The question does not name it, so it stays.
5. In the deal stands «we agreed with [[<id of Ada>]]». Ada was not put in, so `mended.py` leaves nothing of it there, neither the id nor her name.

A guest names a **Site**, a page of it and one of its questions. They send no question, no condition and no field of their own.

## The files

- [answers.py](answers.py): **what a guest is given**: a page, the rows of a question, words and sound, a picture, and that something is not as it was. Read it with care: here it is decided which fields go out.
- [who.py](who.py): **who looks**, a person or a link: by the key of a link, its cookie or a login; and the note that they were there.
- [mended.py](mended.py): **a text without the ids** of what is not in the **Site**.
- [maker.py](maker.py): **what the maker is told**: what goes out and what stays, and who opened it.
- [test_answers.py](tests/test_answers.py): **a test**: a guest is told what the questions name, and no other field, no id and no file but a picture.
- [test_who.py](tests/test_who.py): **a test**: a key and a cookie open one **Site**, and only while the link lives.

## A Site

```
{"kind": "Site", "name", "by"?,
 "pages": {"": {"name", "html", "asks"?: {"deals": question}}, "proposal": {…}},
 "opens"?: {"Article": {"html"?, "asks"?}, "Transcript": {"calls": {"words": {"pick": "/segments", "fields": ["speaker", "text"]}, "sound": {}}}}}
```

It holds what its maker said yes to: the HTML of each page and its questions, already filled. The core reads no HTML and knows no piece of a page.

- `pages`: by address: small letters, digits and `-`. The empty one is the first page. A **Node** that is a page of its own has its id for an address, and is there only while that **Node** is in the **Site**.
- `opens`: what is shown of a **Node** of this **Kind** that is opened inside the **Site**, at the address of its id. `{of}` in its HTML and in `of` stands for that **Node**.
- `calls`: what of it may be read at a service. With `pick` and `fields`: the lines of a list, and of each only these fields; `call` says which call of the service that is, when the name is another. With nothing: a
  file, such as the sound.

**A question** is checked when the **Site** is written, by [`language/site.py`](../language/README.md), so a wrong one is refused then and not when a guest asks:

| Word | What it is |
|---|---|
| `kind`, `fields` | which **Kind**, and which of its fields go out. Both are needed |
| `of` | these **Nodes** and no search: an id, a list of up to 100, or `{of}`. Then `where`, `order`, `desc` and `lim` are left out |
| `where` | a condition over `record`, in the form of `find` ([nodes](../nodes/README.md)) |
| `order`, `desc`, `lim` | `at` (when it was changed, the usual), `seq` (when it was made) or `record.<field>`; the last or greatest first, unless `desc` is false; how many, 50 unless said, 100 at the most |
| `facts` | which kinds of **Fact** come along, of the newest 100 |
| `links` | `{name: {link, dir, fields, kind?, names?, links?}}`: what is tied to each row, by which kind of link, `out` or `in`. Four at a row, and four below them |

At a link, without `kind` any **Kind** will do. `names: true` gives also the bare names of those at the other end that are not in the **Site** and not marked: who was in a meeting. It needs `kind`, and a link that a
**Package** declared. What was said in a meeting stands at a service, and the **Panel** asks for it by `about`: `ask` asks no service, or a slow one would hold up a page.
A link that is a **Right** is refused: who may do what is no answer to a guest.

## What always holds

**What is in a Site** the database decides anew in every statement. A guest gets a **Node** when both are true:

1. **Its maker sees it now**, and the **Site** is for this guest: they have a **Right** to see it, or its maker made a link to it for them.
2. **It is in the Site**: it, or something above it, was put in by a link `shown_in` (kind 10), and nothing above it says `inside_only`. Of what comes along with it, only what whoever put it in may
   change: nobody lets out by a **Collection** what they only see.

Above a **Node** stand the **Collections** it lies in, and what a link leads to whose `LinkKind` says `"brings": true`, at any depth. So an article that comes later into a category that was put in is in the **Site** by
itself. `inside_only`, on it or on anything above it, wins over all: also over another category without the mark, also when it was put in by hand. It counts as soon as it is written.
Who writes a **Site**, puts something in and takes the mark off: [access](../../sql/access/README.md).

- **`shown_in` gives no Right.** A guest gets what the questions of the **Site** name, and no more of it.
- **A page is a script**, so but for its maker nobody gets a **Site** until a **Keeper** switches on the **Setting** `scripts_for_others`. It is off unless said. `scripts_for_guests`, on unless said, closes every **Site** to guests and links at once when it is switched off. Both are asked when a page is given out, and keep nobody out of a **Group**.
- **Whoever signs in and has the Right to see a Site** may read its whole text at `/v1/node/{site}`, its questions too: they are no place for what guests should not know.
- **The text is the owner's own** (`by` = `owner`). One that somebody else wrote last nobody sees, for it shows what its owner sees.
- **The eyes of a guest.** Whoever sees the **Site** and is signed in opens it at the same address and gets exactly what a guest gets: the same questions, the same wall. So its maker looks before anybody else has a **Right** to
  it, and at any time after. Of the maker's own look nothing is written.
- **A new text of a Site that others have** is looked at before the yes as a **Site** of its own: `{"kind": "Site"}` with the new text and what is put into it, tied to the first by `owned_by`. While it lives, its maker
  finds it at the address of the first, by the same questions and the same wall: guests do not see this. They get the first, and nobody else is told that there is another. At the yes one write gives
  the first the new text and what was put in, and ends the other. To see what guests see now, the maker opens a link where they are not signed in.
- **One answer for all that a guest does not get:** not there, not for them, not in the **Site**, ended. They are never told apart.
- **A mistake in this folder** can at the most show a wrong field of a **Node** that is in the **Site**, or the name of one that is not; never another **Node**.

**What goes out:**

- **A row** is `{id, at, <the fields named>, facts?, <each link by its name>, cut?}`. `cut`: more are tied to it than are given, 200 by one link and 1000 in one answer. A field that is empty is left out.
- **A Fact** is its body and `written`, its time. Who wrote it is not said. One with a value that is only the id of a **Node** which is not in the **Site** is left out whole.
- **Every text is mended**, HTML and fields. `[[<id>]]` of a **Node** that is not in the **Site** goes out as nothing: neither its id nor its name. `[[Ada|<id>]]` becomes `Ada`.
  An id by itself goes. What the maker does not see themselves has no name here, nor what whoever wrote that text last does not see now: an id that somebody knows tells them no name.
- **A page** is `{site, name, html, asks: [names], to: [addresses], by, told?}`. `site`: what the whole **Site** is called.
- **A sound** only while the maker of the **Site** is its owner. A stream of words as they are spoken is not given: nothing cuts its lines.
- **`wait`** gives `{n}` as soon as something in the **Site**, or above what is in it, is not as it was. `n` is a mark and no number: it says nothing about how much is written in the **Brain**. `n` null: the **Site** is there no more, or its maker said yes and the
  one that was to come has ended. Ask for the page again.

**A link** is a **Node** that the maker of the **Site** tied to it by `owned_by`, and is no **Account**, no **Group** and no **Site**. A **Package** makes it, and the core does not know its **Kind**. It has no **Right** anywhere: whoever comes by it is not signed in, and gets what this **Site** shows. It ends as every **Node** does, and with the **Site**; and
when the **Setting** `share_outside` is off none opens.

- **Its key** is the id of that **Node**, closed with the key of the **Brain** for this one purpose. It is written down nowhere, and the maker of the **Site** alone gets it again whenever they ask, by their own hand.
  It stands behind `#` in the address, so no server hears it. When that key of the **Brain** is changed twice, all links have to be sent anew.
- **The cookie** they get for it holds for `/shared/{site}` alone: `HttpOnly`, `Secure`, `SameSite=Strict`. At each request the database is asked whether the link still opens. When it does not and the person is signed
  in, they are looked at as that person.

How long the cookie lives, and how often one guest may ask in a minute, are the **Settings** `site_visit_hours` and `site_asks_a_minute`; by a link that is one cookie, else all who have
the link would share one count. How many keys may be shown from one place in a minute, right or wrong, is the **Setting** `site_keys_a_minute`: many guests may sit behind one address. All is counted in the process, as sign-ins are. How many sounds are heard at once is counted for all who came by one link together
(`files_at_once`), so some of them may have to wait for others.

**Who opened it.** Each page that is given to a guest notes that they were there: one row in the table `cursor` for each guest or link, written over each time, and it ends with the guest or with the **Site**.

- **The two stand together.** Only when it was noted the page says `told: true`, and at its foot the guest reads that the maker sees it.
- **The maker alone is told**, by `maker.brings`: who, and when they were there last. How often is kept nowhere. Whoever else may change the **Site** is not told.
- **The maker's own look is not noted**, also when they come by a link while they are signed in.
- **Whom the maker does not see is not named**: only that somebody was there, and when.
- It is no **Fact** and no news: no question of a **Site** can show it to another guest, and it wakes nobody who waits. A page that stands open asks anew when something changed, and that counts too.

## Doors

A `Guest` is `{caller, counted_as, signed_in}`. Which address leads to which stands in [addresses.py](../server/addresses.py), and what each takes and gives in the contract [api](../../../shared/contracts/api/README.md).

| Function | Gives | Refuses |
|---|---|---|
| `who.enter(host, request, site, key)` | the cookie, as a text | 403 `not_from_here`; 404 `not_found`; 429 `too_often` |
| `who.guest_of(host, request, site, login=None)` | the `Guest` | 401 `sign_in`, whether there is such a **Site** or not; 429 `too_often` |
| `who.opened(guest)` | whether it was noted that they were there | |
| `who.key_of(caller, site, link)` | `{key}` | 404 `not_found` |
| `answers.page(guest, at="")` | a page | 404 `not_found` |
| `answers.ask(guest, at, name)` | `{rows, cut?}`. `cut`: the question has more rows | 404 `not_found`; 413 `too_big`: more is in the **Site** than may be sorted |
| `answers.about(guest, node, name, after=None, limit=None)` | `{items, after, total, next}`, as `connections/ask.ask_about` | 404 `not_found`; what the service refuses |
| `answers.play(guest, node, name, start=None, file=None)` | the pieces of a file | the same |
| `answers.picture(guest, id)` | a `Page` | 404 `not_found`: any other file too |
| `answers.wait(guest, since=None)` | `{n}`, or a `Waits` for 25 seconds that gives it | 404 `not_found` |
| `maker.brings(caller, site, ids=None)` | `{brings: {what was put in: {out, inside}}, missing: {an id: None or a name}, opened?: [{at, who?}], opened_cut?}` | 403 `not_allowed`; 404 `not_found`; 413 `too_big`: over 100 ids |

`brings` counts what comes along with each thing put in, as far as the caller sees it: `out` go out, `inside` stay. Parts of another **Node** (`owned_by`) are not counted. `missing`: of the ids asked for, those a guest
does not get. None: it was not put in. A name: what says `inside_only`. An empty name: the caller does not see what says it. So the maker is told before they put something in, too.

Putting in and taking out is an ordinary `link` and `unlink` of [nodes](../nodes/README.md), and the text of a **Site** an ordinary write. Where the rules above say no, both answer 403 `not_allowed`.

## Still open

- **The press that accepts an offer.** Not decided, and not in here.
