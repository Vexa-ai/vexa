# signin

Who came: how somebody proves that it is them, and how they are known again afterwards.

- **Concern:** to be sure which **Account** a person is.
- **Without it:** anybody could say that they are Anna, and the database, which believes what it is told of who asks, would show them all that is Anna's.
- **With the others:** it has every write opened by [request](../request/README.md), closes its cookies and links with [keys](../keys/README.md), and takes from [nodes](../nodes/README.md) the **Settings** and how a person is shown.
  `server` asks it who came, `connections` for its pages and the person's own press, `guests` for the count of tries, `erase` for a signature. What each may call: [Doors](#doors).
- **Tried alone:** without a database and a network, on [a Brain in memory](tests/stand_in.py) with made-up people. It is the stand-in of the [contract](../../../shared/contracts/database/README.md) of the database. Written there by hand are what the database keeps about signing in, one service to sign in with, and the reading and
  writing of `nodes`; the test moves the clock. `request`, `keys` and the **Settings** of `nodes` run as they are.

## Anna signs in for the first time

Boris, a **Keeper** of the **Brain**, put anna@acme.example on the list. Anna opens the page and presses «Sign in with House ID»:

```
1  Anna goes to House ID       what is needed on the way back goes along, closed into a cookie       round_trip
2  House ID sends Anna back    its answer counts once, and only in the browser that left             round_trip
3  may Anna come in?           yes, anna@acme.example is on the list                                 admit
4  who is Anna here?           nobody yet: Anna gets an Account, a Group, and what waited here       new_account
5  a login begins              it lies closed in a cookie of this browser, and nowhere else           login
```

After that every request brings the cookie, and each time it is asked: is the login over, and may Anna still come in? When Boris takes Anna off the list, Anna is out within 15 seconds, and so are the programs that act for Anna, the keys made for Anna on the machine, the jobs done for Anna, and whatever Anna signs with a key of their own.

## Two kinds of people

- **Our own**: on the list, and House ID itself says that the domain of the address is ours. An address alone is not enough, for anybody may open an account somewhere with an address of ours.
- **Those it is open to**: everybody, or those on a second list, or those for whose address an invitation waits. The **Keepers** say which.

Whoever may come in may also say yes on the confirm page, to what waits for them alone; but there the word of a service counts only when it is the `trusted` one. What a yes may do is asked of the **Right** as everywhere: for the whole **Brain** only its **Keepers**.

A second way to sign in is added only to an **Account** of the same kind. Whoever comes off the list, and may come back as everybody may, begins with a new **Account**: what they had as one of our
own waits for them on the list.

## The files

Read these three with care:

- [admit.py](admit.py): **who is let in**, and whether they still are.
- [round_trip.py](round_trip.py): **the way to a service and back**. Every look at its answer stands here.
- [new_account.py](new_account.py): **whose Account it is**, and the first time, when there is none.

The others:

- [login.py](login.py): **a login**: how it begins, goes on and ends. No login, key or signature outlives the 90 days that stand here.
- [pressed.py](pressed.py): **was it the person?** Whoever says yes to something must have pressed the button themselves, on our own page, and the page must have been drawn for them. Also whether they signed in again just now.
- [provider.py](provider.py): **the services one can sign in with**. Each is a file on the machine, below.
- [credentials.py](credentials.py): **several ways in for one person**: one is added, seen or taken away. The last one stays, or nobody could come in as this person.
- [link.py](link.py): **a link that lets in once**, for a **Brain** with no service and for made-up people beside one. A command on the machine prints it. Whoever has to sign in again is asked to open one, and comes back to the page they were on; somebody else who signs in there does not.
- [code.py](code.py): **another browser is let in by a code**: it shows the code, and one types it and says yes where one is signed in already.
- [signed.py](signed.py): **an act signed with one's own key**. The public half lies on the machine; whoever brings the act may be somebody else.
- [program/](program/README.md): **a program comes to act for a person**.

And four that all of them use:

- [forms.py](forms.py): **what they hand to each other**: a way in, a login, what a service proved.
- [host.py](host.py): **the host one signs in at**, its cookies and the fields of a form sent to it. A login of the main host opens nothing on the host of the confirm page: one signs in there once more, by the same service or by a link made for it.
- [look.py](look.py): **a plain page**: one sheet of style for all of them, the sign of Vexa, rows, a day in words. It loads nothing and runs no script.

## What always holds

- What could not be read is «not now, try again»: never «nobody», and never «somebody new».
- What may be used once, an answer, a link, a press, is marked as used in the database before anything is given for it.
- What was ended is remembered for 90 days, longer than anything it could have ended lives.
- `Login.at` is the moment the person signed in. It is written once: using a login makes it longer, and never fresher.
- A login begun by a code cannot say yes to another code, add a way in or let a program in. It ends with the login that said yes to it.
- Nothing is written down about somebody who only left for a service, nor that somebody signed in or out.
- The same address at two services is two people, until one of them adds the other: an address may pass to somebody else.

## A service on the machine

One file `<id>.json`, and its secret beside it in `<id>.secret`. Any service of OpenID Connect that confirms addresses will do. At the service one registers `<origin>/api/auth/callback/<id>`.

```json
{"id": "house", "name": "House ID", "issuers": ["https://id.example.com"], "client_id": "brain",
 "auth_url": "https://id.example.com/authorize", "token_url": "https://id.example.com/token", "trusted": true}
```

| Field | |
|---|---|
| `id` | the name of the file; not `link` or `own` |
| `name` | what the button says, when the **Setting** `sign_in_services` gives no other |
| `issuers`, `auth_url`, `token_url` | from the service's own description. By the first of `issuers` its people are known, so it never changes |
| `client_id` | the Brain's name there |
| `trusted` | its word on an address also counts for others: only by it one is one of our own, gets what waited for the address, signs in again and lets a program in. One service at the most |
| `domains`, `domain_claim` | only people with an address in these domains come in by it, and all of them do; where the service says that a domain is really theirs |
| `scope`, `domain_hint`, `picture_host` | what is asked for; how the service is told which domain we expect; the one host pictures are taken from |

A wrong file stops the start. Without any file people come in by a link.

**Made-up people beside a service.** On the server of a trial, real people sign in with the service while made-up ones try things out. No service can confirm a
made-up address. So where the machine's own setting `BRAIN_MADE_UP_PEOPLE=yes` stands, an address that ends in `.test` comes in by a link made on the machine, as in
a **Brain** with no service, and its logins and the programs it let in live on. That ending is reserved and belongs to nobody, so no real person comes in by this. For every other address nothing
changes. Without the setting nobody comes in by a link beside a service, and whoever had is out within 15 seconds. A **Brain** for customers never has it: neither
its compose file nor its chart knows the name.

The **Settings** of the **Keepers**, who comes in, how long a login lives, how often one may try, stand with their meaning in
[settings.sql](../../sql/nodes/settings.sql).

## Doors

This is for whoever writes code that calls these functions. `host` is a `host.Host`, `login` a `forms.Login`, `proved` a `forms.Proved`; they stand field by field in [forms.py](forms.py). Times are whole
seconds since 1970. Any door may refuse with 503 `busy`: it could not be read. The doors of `program/` stand on [its own page](program/README.md).

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `provider.providers` | `host` | `[{id, name, address}]`; empty where people come in by a link | |
| `provider.by_link` | `address=""` | whether this address comes in by a link: everybody where no service is described on the machine, beside one only made-up people | |
| `provider.service_of` | `host, id` | the `provider.Service` | 404 `no_such_service` |
| `provider.services_from` | `folder: str` | the services described there | a `ValueError` that names the file |
| `round_trip.send_to` | `host, service_id, back: {why, to, keep, login}`. `why`: `signin`, `again`, `add` or `program`. For all but the first the person proves themselves anew | `Sent` | 401 `sign_in`; 403 `not_by_this_service`; 404 `no_such_service`; 400 `bad_address`: `to` is not a page of ours; 400 `invalid`: more than a cookie holds |
| `round_trip.came_back` | `host, service_id, request` | `Proved` | 403 `start_again`: late, used, another browser, or the person said no; 403 `address_not_confirmed`; 404 `no_such_service`; 503 `no_answer` |
| `round_trip.wanted` | `host, request` | the page of ours for which they left, while the cookie of that way is there; else `/` | never |
| `login.let_in` | `host, proved, last=None`. `last()`: uses up what holds only once, when nothing else can refuse any more | `forms.In`: the login, the cookies, whether they are new, where to go on | 403 `not_let_in`, `start_again`: somebody else came back; 429 `too_often` |
| `login.account_of_login` | `host, request` | `Login`, or `None`: no cookie, or it is over | 403 `not_from_here`: a write that another site sent |
| `login.sign_out` | `host, login` | the cookies that take it away. What it said yes to by a code ends too | |
| `pressed.form_field` | `host, login, door: str, what: dict, until: int`. `door`: a word of whoever draws the page | HTML: the hidden field of the form, with what the page shows | |
| `pressed.pressed_here` | `host, request, door` | `forms.Pressed`. Whoever does what was pressed asks `core_use_once` first of all in that same write | 401 `sign_in`; 403 `not_pressed`, `start_again` |
| `pressed.signed_in_again` | `login` or None | whether they signed in again within the last minutes. A key never did | |
| `admit.person_still_there` | `host, key: Token` | whether the person this key acts for is still let in. Yes for the **Broker** and the agent, who act for none, and for an **Account** that never signed in | |
| `code.start_code` | `host, request, to` | `{code, until, cookies}` | 403 `not_from_here`; 400 `bad_address`; 429 `too_often` |
| `code.wait_for_code` | `host, request` | `{state: "waiting" \| "over"}`, or `In`, once | |
| `code.approve_page` | `host, request` | the page `/approve`: the code is typed, then the person says yes | 401 `sign_in`; what `pressed_here` refuses |
| `link.make_link` | `host, address` | `{link, until}` | 400 `invalid`; 403 `not_by_link`: there is a service, and this is no made-up person beside it |
| `link.sign_in_again` | `host, to, login` or None | the page that asks this person to open their link again. Its cookie keeps `to` for an hour | 400 `bad_address` |
| `link.open_link` | `host, request` | GET: a page with one button. POST: `In`, once; `In.to` is the page they were asked on, if it is the same person | 403 `not_ours`; 410 `used_or_late` |
| `credentials.add_signin` | `host, proved`. Who it is for stands in `proved.asked_by`: the cookie does not come with a person whom another site sent | `{service, address, at}` | 401 `sign_in`; 403 `sign_in_again`, `not_by_this_service`; 409 `taken`, `another_kind` |
| `credentials.may_add` | `caller`, before they are sent to the service | nothing | 403 `sign_in_again` |
| `credentials.ways_in` | `caller, account=None`; with `account` for a **Keeper** of «all» | `[{way, service, address, since}]` | 403 `not_allowed`; 404 `not_found` |
| `credentials.end_signin` | `caller, way, account=None` | nothing. What came in by it is over | 403 `not_allowed`, `sign_in_again`; 404 `not_found`; 409 `last_way` |
| `signed.do_signed` | `host`; `caller` who brings it, `content, signer, signature, request, try_only` | `{account, hash, results, fact?}`. The signer acts | 403 `not_signed`; 403 `not_let_in`: the signer is not let in any more; 400 `invalid`; 409 `already_done`; what `nodes` refuses |
| `signed.check_signature` | `content, signer, signature` | `{act, ops, hash, until}` | 403 `not_signed`; 400 `invalid` |
| `host.form_of`, `host.one` | `request`; `fields, name` | the fields of a form that was sent; the value of one that came once | 400 `invalid` |
| `look.page` | `title, inner, leads_on=False, service=""`, the service it is about | a plain page of ours | |
| `look.rows`, `look.day` | `pairs`; `moment` | names and values under one another, escaped; «1 January 2028» | |
| `look.BY_A_LINK` | | what a page says where one can sign in with no service: open the link you were given | |
| `host.ON_THIS_COMPUTER` | | the names of this very computer: only there an address may go without https | |
| `host.own_path` | `to` | whether this address leads to a page of ours and nowhere else | never |

`program/` also calls `admit.still_admitted`, `admit.kept_way` and `admit.way_from`, and `login.end_of_memory`.
`ids_from`, a setting of the machine, is only for a **Brain** of before the move: what the ids of its **Accounts** followed from. It goes 180 days after the move: whoever had not signed in by then comes as somebody new.

**After `came_back`,** by `proved.why`:

| `why` | Called | Then |
|---|---|---|
| `signin`, `again` | `login.let_in` | for somebody new the first **Connection**, and from there on to `In.to`; else straight to `In.to` |
| `program` | `login.let_in`, then `program/agree.ask_person` | the page it gives |
| `add` | `credentials.add_signin` | back to `proved.to`, with `proved.cookies` |

## Its tests

Each by itself, from the folder `brain`: `python3 -m unittest core.api.signin.tests.test_login`.

- [test_who_comes_in.py](tests/test_who_comes_in.py): nobody comes in who is not let in, or as somebody else.
- [test_login.py](tests/test_login.py): a login is over when it should be, and one in use never looks fresh; what another browser that a code let in may do.
- [test_round_trip.py](tests/test_round_trip.py): an answer is taken once, from the browser that left; one more way in, and one less; the ids of before the move.
- [test_pressed.py](tests/test_pressed.py), [test_link.py](tests/test_link.py), [test_signed.py](tests/test_signed.py): what counts as a person's own yes, a link, a signature.
