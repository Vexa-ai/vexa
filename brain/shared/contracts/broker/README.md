# broker

How the **Brain** asks an outside service and a model, and how an **Event** comes in. Version 1.

- **Concern:** what the **Brain** and the **Broker** say to each other.
- **Without it:** the two are written and started apart, and a call refused by the one would be news to the other.
- **With the others:** the API asks: [`core/api/connections`](../../../core/api/connections/README.md). It is asked by the **Broker** at `core/api/server`.
- **Tried alone:** each example is held against its form by `shared/checks/examples`. `StandInBroker` of [`shared/stand`](../../stand/README.md) stands in for the **Broker**. The [Broker](../../../../broker/README.md) runs the same examples in `broker/tests`, by the names of their files:
  those of the forms that [sides.json](../sides.json) lists, and no others.

The **Broker** is a program of its own, and the only way out and in. It holds every key to an outside service, so that no key is where **Automations** and **Agents** run.

## Anna's calendar is read

An **Automation** of the meetings looks into Anna's calendar:

```
1  the calendar is declared: at which address, and which calls there are            a Connection: broker.schema.json, `connection`
2  Anna allowed this one Automation to read it, until December                       a Grant: `grant`
3  the API asks: this Connection, this call, for Anna, by this Grant. It signs that  `request`
4  the Broker looks at both again, takes Anna's key, asks the calendar
5  it gives back only the fields that the declaration names                          `answer`
```

The API sends no address and no key: it names what was declared. Had somebody talked an **Agent** into sending Anna's notes to a stranger, there would be no call for it: **no call that sends is ever declared**, mail is only drafted.

When a service has news, it calls the **Broker**. The **Broker** looks at the signature and writes one **Fact** on the **Connection**: `event`.

## The files

- [broker.schema.json](broker.schema.json): **the forms**, and beside each field what it means and what is refused.
- [inference.schema.json](inference.schema.json): **a question to a model**, its answer, and the lines of a streamed one.
- [by_hand.schema.json](by_hand.schema.json): **what a person does with what is their own**: connect and end, with the examples in [golden/by-hand.json](golden/by-hand.json).
- [golden/asked-of-the-brain.json](golden/asked-of-the-brain.json): **what the Broker asks the Brain**, and is told.
- `golden/`: **an example in each file**. Its name says whether it is taken (`accept-`) or refused (`refuse-`).
- `golden/model/`: the same for a model. `answered` in a refused one is what the **Broker** says to it, an HTTP status or a reason.

A new API and a new **Broker** go out together: neither speaks with the one of before.

## What always holds

**What may be asked**

- **Only what is declared**: the **Connection**, the call and its arguments. The **Broker** runs a **Connection** only when a **Keeper** of the **Brain** wrote its text or it came with a **Package**.
- **Nothing is sent and nobody is mailed**: no call that sends, answers, forwards or accepts, none that sets up forwarding, none that carries other calls inside it. The path is looked at again once it is filled in, and it must be the very one that goes out.
- **A service may be written to**, where its **Connection** names such a call: a PUT, a DELETE. Then it is one of the calls the **Broker** has on its own list, letter by letter, and the person said yes to it in the **Grant**.
- **No calendar is written**, for an entry with guests mails them. The scopes that may be asked for are listed one by one in the form. `gmail.compose` and `Mail.ReadWrite` could send a draft: there the rule about paths is what holds it back.
- **No money**: a call that moves some would need the approval of the **Keepers** and limits of its own.
- **No cookie and no browser session**, under no name. An address inside our own network is refused.

**For whom**

- **A Grant is written by the person themselves**, for one **Connection** and one **Automation**, 365 days at the most. One that somebody else wrote counts for nothing. Both the API and the **Broker** look at it, each time.
- **Two may act by it and no other**: that **Automation**, which then says which run it is; and the person at the page of connections, or a reader the API lets see.
- **It ends** when the person takes it back, when its time is over or when the service ends the key. Taken back, the key is gone within a minute. To connect again is a new **Grant**.

**What comes back**

- `refused` will never succeed as asked. `failed` may later. Neither says anything of the key, or in the words of the service.
- **Asked twice, done once.** `ok`, and what the service itself `refused`, are kept for 24 hours by `request_id`, and the same number gets the same answer, while its **Grant** holds and the account it was asked with is there. What was `refused` before the service was asked, such as a sign-in that is over, is looked at anew. `failed` is not kept: it is tried again. The service is not told that it is the same, so where an answer was lost it may do it twice; only a draft of a mail is not made again, as below.
- **One Event is one Fact**: the same one again is 409 and writes nothing. The **Broker** says by an event of its own that somebody connected; who that is and which account it took from the signed call and from the answer of the service, never from a page or an address.

## Doors

| Who asks | Address | Form of the question | Form of the answer | A no |
|---|---|---|---|---|
| the API | `POST /request` | `broker` `request` | `answer`: `ok` with `answer` | in the same form: `refused` or `failed`, with `reason`; 400, 401 |
| the API | `POST /stream` | `broker` `stream` | `broker` `line`, one for each message. `mark` begins at 1 again when the **Broker** opens the feed anew: it is no lasting place | 409 `refused`, 503 `failed`, 400, 401 |
| the API | `POST /bytes` | `broker` `bytes` | the bytes, 200 or 206 | 409, 503, 400, 401 |
| the API | `POST /own`, `own: "inference"` | `inference` `request` | `inference` `response` or `stream` | 404 `not_found`, 409, 503, 400, 401, 413 |
| the API | `POST /own`, `own: "call"` | `broker` `own_question` | `broker` `own_answer` | as above; what the service itself refused comes with 200 |
| the Broker | `POST /v1/fact`, `{node, body, source}`, on the Node of the Connection | `body`: `broker` `event` | 200 or 201 | 409 with «already exists» in `error`: it counts as written. 400 and 413: such an event is never taken, one nested deeper than 64 or too large for instance; it is not asked again, and the log of the **Broker** says so. Any other: asked again |
| the Broker | the same, on the Node of the Grant | `body`: `broker` `grant_state`, `active` or `expired` | the same | the same |
| the Broker | the same, on the Node of the Grant of a login it keeps for a program | `body`: `broker` `held_state` | the same | the same |
| the Broker | `GET /v1/may-use/{id}?as=<Account>`, before somebody asks by the key of another | | `{may}`. The **Brain** alone decides it, by the act `use` of its rules. No answer is a no | 404 `{error: "not found", id}` |
| the Broker | `GET /v1/node/{id}`, `GET /v1/walk`, `GET /v1/health` | | the Node; the **Connections** it goes out through, asked as `?kind=see&dir=out`, with the **Settings** that only it holds to; `health` names the **Account** of «all» | 404 `{error: "not found", id}` |

The key of the **Broker**, `broker` of [keys](../../../core/api/keys/README.md), opens only these five addresses, and `/v1/event`, which nobody asks yet. The fields are `person`, `automation`, `run_as` and `as` where the rest of the **Brain** says **Account**.
What a person does by hand at the **Broker**, with a statement of who they are and no signature, all by POST and with the form `by_hand`:

| Address | What for |
|---|---|
| `/api/own/{id}/view` | how a **Connection** stands that they described, before they say yes |
| `/api/own/{id}/connect` | the yes, with a key or an app of their own |
| `/api/own/callback` | they came back from the service with their own app |
| `/api/own/{id}/disconnect` | they end it |
| `/api/broker-grants/{id}/authorize` | a sign-in at a service begins, for a **Grant** |
| `/api/broker-grants/{id}/key` | a key made there, in place of that sign-in |
| `/api/connections/{id}/grant` | an account at a service, kept apart, is let be used by a **Grant** |

The accounts themselves, their sign-in and their end, and the statement, go by `broker/contracts/credential-broker.v1`. What came back from any sign-in is taken by the API, under `/api/auth/callback/`.

### Signed

The exact bytes of the body are signed Ed25519 with the key of the API: `Brain-Signature: ed25519=<base64url>`. A bad signature, or `sent_at` more than 60 s from the clock of the **Broker**, is 401.

`Brain-Signature-PQ: mldsa65=<unpadded base64, - and _>` may stand beside it: ML-DSA-65 over the same bytes, domain tag `brain/request/v2`. By `VEXA_PQ_MODE`: `off`, the usual, passes over it; `accept` looks at it when it is there, and once the
**Broker** has such a key of the API it must be there; `require` refuses without it.

### A Connection

Its body says by exactly one of three fields how it is opened. One that has none or several is opened by nobody.

- `auth`: by a sign-in at the service, or with no key of a person. It is the form `connection`, came with a **Package**, and stands at the key `connection:<name>` of the **Account** of «all». A **Node** of the same name elsewhere is not it.
- `key_in`: by a key of one's own. `{kind, service, host, why, key_hint, key_in, headers?, calls: {name: {path, args?, reads}}, check: {call, args?}}`: `key_in` is `bearer`, `token`, `basic` or the name of the header the key goes in, and `check`
  the call a new key is tried with.
- `provider`: by an app of one's own at a service the **Broker** knows. `{kind, provider, why, org?}`.

The last two a person describes for themselves. They are asked by `own_question` and only read.

What the form cannot say:

- Arguments fill the path first. The rest are query values on GET and DELETE, else a JSON body, where a dotted name makes a nested field.
- `sign_in.own_key`: a person may also give a key they made at the service. The **Broker** asks with it whose it is, by the call named there: a GET of the same body with no `{name}`. It keeps the key only when the service knows it and each
  field of `refused` is false in the answer, so an administrator's is not taken.
- `body` with `{hook.url}` or `{hook.token}`: the **Connection** has a `hook` with a `scheme`. The **Broker** makes that address for the person at the first such call, and fills it in itself: nobody else ever sees the secret.
- `form: "read"`, on a GET: the answer is a mail, as its headers by name, the text, labels, and `auth`: `pass`, `fail` or `none`, what the receiving server said of the sender. Only Google's servers are read so far, so it is `none` elsewhere.
- `form: "compose"`, on a POST: the arguments are `to` and `body`, and at will `cc`, `subject`, `thread`, `in_reply_to` and `references`. A draft is made at most once for a `request_id`, 20 an hour for a **Grant**. When the service may have made it and did
  not say so, the answer is refused `check_drafts`, and the same request sends nothing more.
- `credential.oauth2`: an extra parameter of the sign-in is no cookie or session by its name either, and the call named next to `at` is a GET of the same body with no `{name}` in its path. The **Broker** has a list of its own beside this one, for each
  client and **Connection**: which scopes it may ask for, and under which paths its calls lie.
- `host: "{org}"`: each company has an address of its own there. A person says where they sign in, in `where` of the question that begins it: the address of the **Connection**, one of a few others, or their company's. The answer of the sign-in names the address
  of their data. Both count only when they end as the service's own addresses do, by a list of the **Broker**, and every call of theirs goes to that one. How long a key is good such a service does not say: after a 401 the **Broker** renews it and
  asks the same once more, but a POST never.

### A stream

One socket to the service for each **Connection**, person, declaration and set of arguments: a second reader joins it. The API looks at least every 15 s whether each reader may still see what the feed is about, and drops one who may not.

### An address for events

`/hooks/<connection>`, or one of each person's own where `hook` has a `scheme`. Its **Fact** is `{kind: "hook", connection, event_id, body}`, `event_id` 255 signs at the most. That somebody connected: `event_id` `connect:<grant id>`, body `{event_type: "grant.connected", person, grant, account}`, after
`active` stands on the **Grant**. The API counts such a **Fact** only when the **Account** of the **Broker** wrote it.

A service that only says that something changed, as Google does (`scheme: "token"`), sends no body: its event is the headers that are kept, `x-goog-channel-id` as `x_goog_channel_id`, `person`, the **Account** whose address it
is, and `at`, when it came. What changed is asked by a call. Without the secret of that very address nothing is taken: 401, and nobody is woken.

The **Broker** ends it by itself when the person is erased, before the accounts at services; when the last account it served is disconnected; and, where the key is kept under a **Grant**, with the last such key of that person. With `stop` it ends it at the service too, by the call named there, before the key goes. It does not wait for the answer.

### What stays of a person who was erased

`POST /api/connections/erase` destroys their keys, what services sent and every row that is theirs. What stays holds ids, words of the program and times, never an address, a name or a text of theirs:

| What | Holds | Why, and how long |
|---|---|---|
| `audit` | the id of the **Account**, of its login and of what it had connected, what was done with a key and when | it is written before each use of a key, and says afterwards who used one. Each line goes after a year, one about an event after `hook_events_days`, a **Setting**, usually 14 |
| kept answers | what a service answered to a request, encrypted | the same request gets the same answer. 24 hours; at once where the key was kept under a **Grant**, and with the account it was had with |

### A question to a model

`POST /own`, `own: "inference"`, 64 KiB at the most, one signature taken once. The API asks as one person, and names a **Node** and a model. The **Broker** holds the key, what the person agreed to, and their budget.

| `call` | What it is | Agreed to as | Answer |
|---|---|---|---|
| `messages` | a turn over up to 64 messages of text | live notes | one JSON answer |
| `web_search` | one message, one public web search | web updates | one JSON answer, each finding with its sources |
| `chat` | one message, a reply | chat | a stream when `stream` is true, else one JSON answer |
| `chat_tools` | a turn that may call one tool, `round` turns after the first | Brain mode; with `task`, web updates too | a stream |
| `spent` | what the key that pays for all cost today and this month, and whether its day is full | that it pays for all | one JSON answer |

**A key that pays for everybody who has none.** A **Keeper** of the **Brain** lets their key do so on the page where it is connected, and only then is `for_all` taken with it: `record` names that key, `as` the person the job is for,
and `for_all` the most this job may cost. Whether that person agreed the API has asked. It is counted beside whoever's key it is: by job, and in one row for the day and the month of the whole **Brain**. The bound of a day is the
**Setting** `paying_key_day_most_cents`; a question that does not fit under it is `full_today`, before it goes out. Here each question is paid once by its `nonce` alone, so a job that was put down begins its talk anew the next day.

- **A check.** Any call with only `job`, `created` and `model` (and, for `chat_tools`, `consent_revision` and `task`) asks
  whether this job may use this model now. It sends nothing to a model and spends nothing. Its answer is `ready`.
- **`model`** comes from a **Setting** of the **Brain**, which its **Keepers** alone change: its name, what it costs, how much it reads and thinks. The **Broker** knows none of its own and
  counts by what it is told. With no price, or one of 0, the answer is `bad_model`. So a new model or price needs no new version, and there is one list, which cannot differ from another.
- **What is reserved** before a question is the most it can cost: a token for each byte sent, for a search all that the model reads, and the whole of `max_tokens`, because what a model thinks is paid as
  an answer. Once the cost is counted, the rest is free again. All of it is, when the service took no question: it answered with an error, or was not reached. The same `nonce` may then be asked again.
- **What the person agreed to** is a text and two sums. Clearer words, another model or another price ask nobody. Only when the text comes to let the **Broker** do more, or to cost more, does the use stand still:
  the key stays, `inference_disabled` is the answer, and one press on the new text lets it go on, for the jobs that waited too.
- **`created`** is when the person asked for the job. It must be later than their consent to that use and not in the future.
- **`consent_revision`** is the number of the person's yes to `chat_tools`. It stays with another limit or a new key; taken back and given again it is another, and the older one is `changed`.
- **`job`** has one budget over all its calls. It is an id made from the record's id and the time the person asked for
  the job, so a job asked for again counts afresh. One job has one `web_search`, one `chat` or one first `chat_tools` turn (a
  task counts its turns apart), and one turn of each later `round`; for `messages` one `nonce` is used once. A second is
  `duplicate_request`.
- **`messages` of `messages`** end with one of the person: the service goes on from no answer that others began. No form can say which is the last, so `broker/tests/test_own_keys.py` tries it.
- **`messages` of `chat_tools`** are the first message, then for each round what the model gave, its `tool_use` last, and the `tool_result` with the same id: 1 + 2 × `round` entries, at most 256 KiB as sent on.
  What stood before the call goes back as it came, or all that was thought is left out of every message: the service refuses thoughts that were changed. `public_web_search` is offered only in a task. The Broker offers it and the
  agent runs it, as a `web_search` call.

The answer:

- **`stop_reason`** says how it ended. `max_tokens` and `model_context_window_exceeded`: it was cut off, and a call in it is left out. `refusal` and `schema_enforcement_failed`: the model declined or broke
  off, and there is no text. All of them are paid.
- **200, JSON:** `{status: ok, answer}`. `usage` is the metered count and its cost in millionths of a US dollar.
- **200, `application/x-ndjson`:** a stream. Each `draft` line holds the whole text so far; the last line is `ok` with the
  answer, or `failed` with a reason. No line after the last.
- **409, or 404 for `not_found`:** `{status: refused, reason}`: it will not succeed as asked. `budget_exceeded` has `needs: {limit, cents}` too, also as the last line of a stream: which limit stands in the way, `unit` for one job
  or `month`, and to what the person has to raise it for this one question. So a limit is never passed, and nobody has to guess.
- **503:** `{status: failed, reason, retry_after}`: it may succeed later. With `provider_refused` nothing was spent, and the same question may be sent again as it is. What was reserved stays reserved when the cost is unknown.
- **400, 401, 413, 503 with `detail`:** not read as a call: its shape, its signature, its size, or a Broker that is not set up.

A reason is one word of a fixed list. No answer holds the key, the service's own words or its error.

What one may not expect:

- The door takes 64 KiB, and `chat_tools` states 256 KiB: the door's limit comes first. The API looks itself and sends nothing longer: 413 `too_big`. Every sign outside ASCII goes out as an escape of six bytes or more.
- In a stream a refusal too is `failed`, with no `retry_after`: the reason alone tells the two apart.
- The API gives on, in the same word, the reasons a person can do something about: `inference_disabled`, `old_job`, `changed`, `budget_exceeded`, `usage_limit`, `duplicate_request`, `bad_model`, `full_today`. `not_found` becomes
  `connect_first`, `too_many` 429 `too_often`, another that begins with `bad_` 400 `invalid`; `provider_refused` and `bad_model_response` are 503 in their own word, and all else is 503 `no_answer`.
- The texts of an answer that is not streamed keep fields the service added, the list may be empty and `stop_reason` null.
- A check takes any `nonce` of up to 64 characters; a paid call takes 32 hex digits only.
- The two tools and the instructions sent with them are fixed in the Broker, not in the request.
