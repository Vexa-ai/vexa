# program

A program comes to act for a person, and the person says what it gets.

- **Concern:** to let a program act for a person, as far as that person says.
- **Without it:** an assistant could come only with the person's own login or with a key made on the machine, and would get all that the person has.
- **With the others:** it is a part of [signin](../README.md), and asks it to send the person to sign in again, whether they pressed the button themselves, and whether they are still let in. The key is made by [keys](../../keys/README.md);
  what the person can give is read by [nodes](../../nodes/README.md). Only `server` asks it: for its pages and keys, and with each key whether its person is still let in.
- **Tried alone:** without a database and a network, on the [Brain in memory](../tests/stand_in.py) of `signin`. The **Groups** and **Connections** of the person, and the page of a program, are given by the test.

## Anna lets an assistant in

Anna gives an assistant on the computer the address of the **Brain**. It asks where one signs in, and opens a page in Anna's browser:

```
1  the assistant says who it is     «Helper», and that its key goes to this very computer             register
2  Anna signs in again              so that nobody else at this desk can say yes                       agree
3  Anna sees who asks, and chooses  all she has, or the Groups she ticks: none is chosen for her        agree
   and into which Group it writes   asked only of who is in several: the one they worked in last is chosen already
4  Anna presses «Let it in»         the assistant gets an Account of its own, and a code              agree
5  the code becomes a key           for an hour; with it comes a text that renews the key             tokens
```

From then on the assistant sees what both it and Anna may see. When Anna ends it, every key it has is over at once, on every computer.

Its name proves nothing: anybody may call their program «Helper». What counts is where the key goes, and that the page shows.

## The files

- [register.py](register.py): **who the program says it is, and where a key of it may go**: to this very computer, or to an address of the **Setting** `program_addresses`. It also tells a program where and how to ask. Read this one with care.
- [agree.py](agree.py): **the page where the person says yes**, and what happens when they do.
- [tokens.py](tokens.py): **the key, what renews it, and its end**. Also the list of a person's programs.

## Where a key may go

A program on the person's own computer needs nothing: any port of `localhost` will do. Everything else stands, whole, in the **Setting** `program_addresses`, which the **Keepers** of the **Brain** change with
`POST /v1/setting`; it counts within fifteen seconds. An address taken off the list gets no key any more, and no renewal: what was given before ends within the hour.
A program may name ten addresses, some of them unknown here: only the one it asks for is judged. An unknown one is told to the person, whole, with who can let it in.

The usual list, and where the maker says so:

| Program | Address | Read on 30 December 2026 at |
|---|---|---|
| Claude, on the web, the desktop and the phone | `https://claude.ai/api/mcp/auth_callback` | claude.com/docs/connectors/building/authentication |
| Cursor, on the web and its agents | `https://www.cursor.com/agents/mcp/oauth/callback` | cursor.com/docs/mcp, which leads on to docs.grok.com/build/agents-window/mcp |
| Cursor, on the desktop, where it does not take its own `http://localhost:8787/callback` | `cursor://anysphere.cursor-mcp/oauth/callback` | its team, at forum.cursor.com/t/165019 |
| ChatGPT and Codex | `https://chatgpt.com/connector_platform_oauth_redirect` | developers.openai.com/plugins/build/auth |
| Perplexity | `https://www.perplexity.ai/rest/connections/oauth_callback`, `https://enterprise.perplexity.ai/rest/connections/oauth_callback` | perplexity.ai/help-center/en/articles/13915507 |

Claude Code and VS Code on a computer come back to that computer, and need no line. VS Code in a browser or in a remote window comes back over `https://vscode.dev/redirect`. That page sends on to where the program that began says,
so it is not in the list: a **Keeper** may add it.

An address with a scheme of its own, such as `cursor:`, goes to whichever program on that computer took the scheme. So the page never says it is Cursor: it says «a program on this computer», as with a port. A program that only listens there gets
a code it cannot use, for it does not know what the code was asked with (PKCE).

## The installer only looks

Whoever installs **Packages** from a terminal comes the same way, and asks with `scope=look`. That word is not among those the **Brain** names to every program: many ask for all they read there. Its key sees what an install would change, in every **Group** the person keeps, and can write nothing. It gets no **Account**, lives an hour and is
not renewed. The install itself waits for a yes on the confirm page.

## What always holds

- Nobody gives more than they have: the program of a guest gets what the guest has.
- With every request it is asked whether the person is still let in, by the way they had come in when they said yes. So a program stops as fast as their browser, and so does the key of a job it took.
- Nothing stands chosen on the page that gives a program more. «All» and the list of **Groups** are one choice out of two: what comes with both is refused.
- Saying yes again to the same program puts the new choice in place of the old one, for every key it has.
- The **Group** it writes into is no **Right**: it counts when the program names none, and only while the person is in it. A program let in before this was asked has none, until the person chooses in their Settings.
- When the program or the address of its key is not known, that is said to the person and never sent on: the address may be anybody's.
- A code and a renewal work once. A renewal may be asked for again for two minutes, for its answer may have been lost; after that somebody has a copy, and every key of that row ends.
- What could not be read is 503, never a no: a program that hears a no throws away what it has.

## Doors

This is for whoever writes code that calls these functions. The refusals of `register`, `give_tokens` and `give_back` are in the words of OAuth (OAuth 2.1, RFC 7591, RFC 7009), for programs read them.

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `register.describe` | `host` | where and how to ask: one document for all the `.well-known` addresses | |
| `register.register` | `host, program: dict` | `client_id`, and what was said. Nothing is stored: the id carries it. A program may also have the address of a page of its own as its id, and then does not register | 400 `invalid_redirect_uri`: not one to ten whole addresses; `invalid_client_metadata` |
| `agree.ask_person` | `host, asked: dict, login: Login \| None, group=None`. `group`: into which one this browser wrote last | the page; or `Sent`, to sign in again first; or `Sent`, back to the program with what it did wrong | 400 `invalid`: a program or an address we do not know; 403 `sign_in_again` |
| `agree.agreed` | `host, request` | `Sent`, back to the program: with a code, or with `access_denied` | what `pressed_here` refuses; 403 `sign_in_again`, `not_yours`: more than the person has; 409 `already_done` |
| `tokens.give_tokens` | `host, form: dict` | `{access_token, token_type, expires_in, scope, refresh_token?}` | 400 `invalid_grant`, `invalid_target`, `unsupported_grant_type`; 401 `invalid_client` |
| `tokens.give_back` | `host, form: dict` | nothing. This key ends, and all of its row; the same program on another computer goes on. An unknown key is no fault | |
| `tokens.programs_of` | `caller` | a line for each: `{id, name, home, since, last_worked, given, group}`. `id`: its own Account; `home`: the host its key goes to; `last_worked`: when it last came with a session, or null. `given`: `{right, groups, connections}`. `group`: the one it writes into when it says none, or null | 403 `not_allowed`: a program asks |
| `tokens.works_in` | `caller, program: str, group: str \| None` | nothing. From now on it writes there when it says no **Group**; None: it has to say | 404 `not_found`: no program of theirs, or no **Group** they work in; 403 `not_allowed` |
| `tokens.revoke` | `caller, program: str` | nothing. Its **Rights**, its **Grants**, its keys and the jobs it took are over | 404 `not_found`; 403 `not_allowed` |

Any of them may refuse with 503 `busy`. Where a key may go says the **Setting** `program_addresses`; how long it lives, and a program without use and in all, say the **Settings** `program_key_minutes`, `program_unused_days` and `program_longest_days`.

## Its tests

From the folder `brain`: `python3 -m unittest core.api.signin.program.tests.test_programs`.

- [test_programs.py](tests/test_programs.py): a key goes only where it may, only after the person's own yes, for what they chose, and it ends when they say so.
