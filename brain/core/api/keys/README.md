# keys

What the **Brain** gives out and later knows again as its own: a login, a code, and the key a program comes with.

- **Concern:** whether a text that comes in can be believed.
- **Without it:** anybody could write themselves a login or a key, or change the one they have.
- **With the others:** [server](../server/README.md) asks whose key came in, and reads the files with our own keys by it when it starts. Logins, codes and keys are made by it for [signin](../signin/README.md),
  [tools](../tools/README.md) and the server; [nodes](../nodes/README.md), [changes](../changes/README.md), [guests](../guests/README.md) and [connections](../connections/README.md) have texts closed that come back to them,
  or signed for the **Broker**. It asks the database, by [request](../request/README.md), whether a key was taken back.
- **Tried alone:** yes, with made-up keys and without a database, from the folder `brain`: `python3 -m unittest core.api.keys.tests.test_token`. What the database would hold of a key stands in that test itself. A text for one caller
  and the reading of the files have no test here: [changes](../changes/README.md) tries the first, and [server](../server/README.md) that a missing file is refused.

## A program of Anna's comes with its key

Anna let a program act for her, and it got a key. An hour long it shows this key with every request:

```
1  the key is read           it says: a program, of Anna's, until ten o'clock             token
2  is it from us?            the signature is ours, and nothing in it was changed         sign
3  may this signer make it?  a key «from the machine» counts only when the machine signed token
4  is it over?               the database is asked: taken back? Anna's Account ended?     token
```

Then the program acts, and sees what both it and Anna may see. At one no among the four it opens nothing, and does not hear which.

## The files

- [token.py](token.py): **the keys programs come with**: which kinds there are, who may make each, how long it lives, and when it is over. Read this one with care.
- [sign.py](sign.py): **a text that everybody can read and nobody can change**, such as a key.
- [our_keys.py](our_keys.py): **our own keys**: which this process has, and how they are read from their files.
- [encrypted.py](encrypted.py): **a text that nobody can read either**: the login in Anna's browser, a code; and one for one caller and one question alone, the place where a long answer goes on.
- [as_text.py](as_text.py): **bytes as a text** that an address and a header take.

## Two that sign

The machine has a key of its own, and the API another. A key for the machine or for the **Broker** is signed with the first, and the API does not have it. So whoever gets into the API still cannot make one.

Each text is made for one purpose, such as `login` or `page`. What was made for one does not open for another, so a code is never taken for a login.

## What always holds

- What does not open does not say why: broken, late, somebody else's or taken back.
- What could not be read is no yes: 503, and nothing opens.
- No key is ever written into a **Fact**, into the log, or into an answer to anybody but its owner.
- A key holds ids and no words of a person, for everybody who has it can read it.
- How long each kind lives at the most is a rule of safety and no **Setting**.

## Doors

This is for whoever writes code that calls these functions. `until` is whole seconds since 1970.

**Texts and our own keys: encrypted.py, sign.py, our_keys.py**

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `encrypted.encrypt` | `what: dict, key: Key, until: int` | a text, safe in an address and in a cookie | |
| `encrypted.decrypt` | `text: str \| None, key: Key` | what was put in, or `None`: broken, not ours, or late | |
| `as_text.text_of`, `as_text.bytes_of` | bytes; such a text | the one as the other | ValueError: no such text |
| `encrypted.encrypt_for` | `whom`: what tells this caller and this question from any other; `what_for`, `said: dict`, `seconds` | a text, safe in an address | |
| `encrypted.decrypt_for` | `whom, what_for, text` | what was put in | 400 `other_place`: of somebody else, of another question, broken or late |
| `sign.sign` | `what: dict, key: SigningKey`; `what` carries `until` | `payload.signature`, Ed25519 | |
| `sign.check_signed` | `text: str \| None, key: PublicKey` | what was signed, or `None` | |
| `sign.sign_bytes`, `sign.check_bytes` | `content: bytes`, the `signature`, the key | the signature alone; whether it is real. The **Broker** checks one that stands beside a body, and a person signs with their own key so | |
| `encrypted.Key`, `sign.SigningKey`, `sign.PublicKey` | `.of(purpose)` | the same key for this purpose alone. Without a purpose nothing opens but `sign_bytes` and `check_bytes`. A `Key` holds the one in use, and the one before it, which only opens: so it can be changed without everybody signing in again | |
| `our_keys.keys_from` | paths of files: `encrypting, before, signing, machine, machine_signing, broker_person` | `our_keys.Keys`, None for what is not named. `machine_signing` is read by `command key` alone | the start stops: a file is not there or is no key. It says which, never what is in it |

The first two files are 32 bytes in url-safe base64; that for the **Broker** 32 bytes or more, the same file the **Broker** has; the others Ed25519 in PEM. What is encrypted is AES-256-GCM.

**Keys of programs: token.py**

| `kind` | What it opens | Who makes it | At the most |
|---|---|---|---|
| `machine` | `/v1`, `/mcp`, and an install with its person's yes on a page | the command `key` on the machine | 15 days |
| `broker` | the few addresses of the **Broker**, from inside | the same | 15 days |
| `agent` | `/v1/job` for the jobs of everybody, from inside: for an agent beside the core | the same | 15 days |
| `installer` | the look at what an install would change | [signin/program](../signin/program/README.md), after a yes | 1 hour |
| `program` | `/mcp`, and `/v1/job` when its person let it take jobs | the same | 1 hour |
| `job` | `/mcp`, `/v1/model` when it names a model, and `/v1/site` when the job names a site | [tools](../tools/README.md) | 1 day. It ends with the job: the database says until when |

`token.Token` is what a key says: `id`, `kind`, `account` (who acts by it; None for `agent`), `until`, and as they belong to its kind

| Field | Of | What it is |
|---|---|---|
| `by` | `program`, `job` | the **Account** of the program; None when an agent beside the core took the job |
| `acts_for` | `program` | its person |
| `chain` | `program` | the first key of a row: a program renews its key each hour, and taking back the first ends them all |
| `job`, `session`, `grant` | `job` | its **Node**; the session that took it; the **Grant** it came by |
| `model` | `job` | the person's own **Connection** to a model: `{connection, name, asked_at, consent, use}` |

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `token.check_token` | `text: str \| None` | a `Token`, or `None` | 503 `busy` |
| `token.make_token` | `account: str \| None, for_what: dict, until: int`; `for_what`: `kind`, and the fields that belong to it | the key. Of `machine`, `broker`, `installer` and the first of a row a **Fact** on the **Account** says it, before there is a key; of `agent` one on the **Worker** | 403 `not_allowed`: for the **Account** of a **Group**; 400 `invalid`: for the **Worker**, a kind that is not for this **Account** or that this signer does not make, or too long; 401 `sign_in`: no such **Account**, or it ended; 503 `busy` |
| `token.take_back` | `id: str, until: int, account: str \| None = None`: a key or the first of its row; when it would have ended; with `account` a **Fact** says so | nothing. A second time does no harm | 503 `busy`: not written, ask again |
| `token.HOUR`, `token.DAY` | | seconds | |

## Its tests

- [test_encrypted.py](tests/test_encrypted.py): a text opens with its own key, for its own purpose and in its own time.
- [test_token.py](tests/test_token.py): who may make which key, and when it opens nothing. What is signed is tried here too.
