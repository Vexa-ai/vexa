# broker.v1 · the core ↔ broker contract

brain-broker is the only way out of the brain and the only way in from outside. It holds every outside credential. The core (its
worker) sends it signed requests; it writes outside events into the brain as facts.
Authenticated calls go through the broker; browser work runs in the bot browsers; **nobody here holds a cookie or a browser session.**

## What is in it

| File | What it holds |
|---|---|
| `broker.schema.json` | `$defs`: `request` (core → broker), `answer` (broker → core), `stream` (core → broker, a feed held open), `event` (a webhook, as the fact the broker writes), `grant` and `grant_state` (who may act for whom), `connection` (the body of a Connection node) |
| `golden/accept-*.json`, `golden/refuse-*.json` | must-validate and must-refuse examples, checked by `shared/checks/gates/contractgoldens` |

## Request and answer

- `POST /request` on the broker's private address, body `request`:
  `{v:1, request_id, connection, call, args, as, grant?, run_as?, cause?, sent_at}`.
  - `request_id` = uuid5(item, step): the same step of the same item is always the same request. A request from the core's connections
    door has a fresh id for each press.
  - `run_as` and `cause` come together. Both are left out only by the core's connections door, for the signed-in person named in
    `as`, under their `grant`; a request with `as` null always carries both.
  - The body's exact bytes are signed Ed25519 with the core's key, header `Brain-Signature: ed25519=<base64url>`. The broker holds only
    the core's public key. A bad signature, or `sent_at` more than 60 s from the broker's clock, is 401.
  - **Optional second header (added 12 Dec 2026, back-compatible):** `Brain-Signature-PQ: mldsa65=<unpadded base64, - and _>`, an
    ML-DSA-65 signature over the same exact body bytes, domain tag `brain/request/v2`. It is a separate header because an older
    receiver reads everything after `ed25519=` in `Brain-Signature` as the signature. `Brain-Signature` is always sent and always
    checked. With `VEXA_PQ_MODE=off` (the default) the new header is ignored; `accept` checks it when present and answers 401 if it
    does not verify, and once the door lists the core's ML-DSA key answers 401 without it too, so a configured key cannot be
    downgraded to Ed25519 alone; `require` answers 401 without it. `/stream` and `/bytes` carry the same pair.
  - The core never sends a URL, a host or a secret: `connection` and `call` are names the broker has declared; `args` are scalars or
    lists of scalars, only the names the call declares.
- The broker answers within 20 s: `{v:1, request_id, status: ok|refused|failed, answer? | reason, retry_after?}`.
  - `ok` carries the service's JSON answer (at most 1 MiB); `refused` and `failed` carry a plain reason, never a credential.
  - **`refused`** = it will never succeed as asked: undeclared connection or call, an argument not declared, no grant, an expired or
    revoked grant, `as` or `run_as` not the grant's, a private address, the service said no for good.
  - **`failed`** = it might succeed later: network, timeout, the service's 5xx or 429.
- **Retried, never cached (addition 1).** `ok` and `refused` are kept at least 24 h per `request_id`: the same id gets the same
  answer and the service is not called again. `failed` is never kept: the same `request_id` sent again is tried again, and the broker
  sends the service the idempotency key `hex(sha256("vexa-broker:" || request_id))` where the service takes one, so a call that did
  land is not repeated.
- **Every answer is written back as a fact (addition 3)**, by the worker, as automation.v1 `answer`; then `on_fail` if it was not `ok`.

## Stream call

- `POST /stream` on the broker's private address, body `stream`: `{v:1, stream_id, connection, call, args, as, grant, after?, sent_at}`,
  signed exactly as a request is.
- A call the connection lists as a stream call, with one opening message. The broker opens the socket at the call's path, sends that
  message and reads none, but for the answer when the call declares `first`: what it must hold, as pairs of a JSON pointer and a
  value. Until one message holds all of it no line passes, on every socket anew. A different answer, or none in 10 s, closes it.
- One upstream socket for each connection, owner, declaration of the call and set of arguments. A second stream call for the same feed joins it.
- Each line carries a replay mark. A stream call with `after` gets the lines past that mark.
- The core checks again at least every 15 s that each reader may still see what the feed is about; a reader whose right ended is dropped.

## Grants: who may act for whom (addition 2)

A `request` with `as` = a person must carry `grant`, and both sides check it:

- **Grant** is a node in the connection's collection: `{kind:"Grant", connection, person, automation, expires, calls?}`.
  `automation` is the one identity (a `run_as`) that may act for this person on this connection. It is written by the person themself:
  a Grant whose writer (`by`) is not `person` is void. `expires` is at most 365 days after it was written.
- **Connect:** the person writes the Grant, then completes the connection's sign-in at the broker with the grant id. The broker keeps
  the credential under that id and writes `grant_state {state: active}` on it.
- **Expire:** the broker writes `expired` at `expires`, or when the service ends the credential.
- **Revoke:** the person (or the operator) writes `revoked` at any time; the broker deletes the credential.
- **The core signs `as` = person only under that grant:** the Grant exists, was written by that person, names this connection and
  this `run_as`, has not expired, and its newest `grant_state` is `active`. Otherwise the step is refused and nothing is sent.
  The broker checks the same before it uses a credential. After `expired` or `revoked` nothing is signed or answered under it again;
  a new connect is a new Grant.
- **Two may act under a Grant, and no other:** its automation, with its own `run_as` and `cause`; and the core's connections door,
  for the person themself and for a reader the core lets see, with no `run_as` and no `cause`. The broker checks the same
  Grant for both: written by the person, this connection, the call covered, not expired, newest state `active`.

## Events in

A webhook reaches the front door at `/hooks/<connection>`, which forwards it to the broker only. The broker checks its signature with
the connection's signing secret, then writes one fact as its own identity through `/v1/batch` on that connection's node,
source `broker:<connection>`: `{kind:"hook", connection, event_id, body}`. One fact per (node, `event_id`): a replay is 409 and writes
nothing. The broker's identity may change only its own connection nodes.

**The broker's own connect event** (added 27 Nov 2026, back-compatible). When a Grant's sign-in at the broker completes, and after
it has written `active` on that Grant, the broker writes one more fact of the same shape, as its own identity, on that
connection's node, source `broker:<connection>`:
`{kind:"hook", connection, event_id:"connect:<grant id>", body:{event_type:"grant.connected", person, grant, account}}`.
`person` is the actor of the core's signed call that started this Grant's sign-in, and it must be the Grant's own `person`, or
nothing is written. `account` is the account id in the connection's own answer to the connect call the broker made; where that
answer carries it is part of the connection's declaration (`sign_in.key.account`). Neither is ever taken from a page, a redirect
or a request parameter. One fact per Grant: a replay is 409. The core counts it, as every hook fact, only when its writer is the
broker's identity.

## Connections

A Connection is a node in the brain, its body `{kind: "Connection", name, host, auth: none|service|person, key_header?, grant_days?,
sign_in?, hook?, calls: {name: {method, path, args, money: false, stream?, open?, fixed?, needs?, cap?, keep?, form?}}}`. The broker
reads it from the core and runs it only when the core answers it vouched (written by the operator or by a seed landing) and its body
fits this contract; the core never sends one in a request. A Connection declared by name N is at the operator's key
`connection:N` (`key_id(operator, "connection:" + N)`); a record of the same name at another id is not it. While a person's Grant on N
is live, their own group may see that one record, and nothing else (sight that follows a Grant, 13 Dec 2026).

- `key_header`: the header the key goes in; left out, `Authorization: Bearer`. `grant_days`: the longest life of a Grant.
- `sign_in`: how a person connects a Grant. The sign-in is Google's, with the deployment's client, the way the broker signs in a
  Gmail Grant; the block names no sign-in address and no sign-in connection. `signed_in` is the check of who signed in, `key` the
  call made with the identity the sign-in gave, whose answer field is kept as the person's key. When no call `needs` anything from
  the sign-in, it is for identity only.
- A call: arguments fill the path first; the rest are query values on GET and DELETE and a JSON body otherwise, a dotted name making a
  nested field. `fixed` values always go with it. `cap` is at most `n` calls per `second|minute|hour` for each person. `keep` names the
  only fields of the answer that leave the broker. `stream` with its one opening message `open` is a stream call. `form` reads an
  answer as, or puts the arguments together as, a standard message (RFC 5322). `read` is for a GET: the answer is the headers by name,
  the text and labels, and `auth` (`pass`, `fail` or `none`: what the receiving server said of the sender; only Google's servers
  are read so far, so it is `none` for mail held elsewhere). `compose` is for a POST with
  the arguments `to` and `body`, and at will `cc`, `subject`, `thread`, `in_reply_to` and `references`, no others; it goes as
  `{"message": {"raw", "threadId"}}`. A composed draft is made at most once for a `request_id`, and at most 20 an hour for a Grant.
  When the service may have made it and did not say so, the answer is refused `check_drafts` and the same request sends nothing more.
- `hook`: `signature` says how an event's signature is checked; `keep` names the only fields of the event written into the fact.

- `host` is one public DNS name, https only, no IP literal, port or path. The broker resolves it per call and refuses loopback,
  private, link-local and metadata addresses.
- **No call named `send`** is ever declared, and **no call path sends or reaches past one call**, whatever the call is named: no
  `send`, `sendMail`, `reply`, `replyAll` or `forward` segment, no event answer that mails the organizer or
  attendees (`accept`, `decline`, `tentativelyAccept`, `cancel`), no mail forwarding or inbox rule (`forwardingAddresses`,
  `autoForwarding`, `messageRules`), no batch (`batch`, `$batch`, `%24batch`: a batch carries other calls inside it), each in any
  case and after `/`, `:` or `.` (so `microsoft.graph.sendMail` too), and no chat's or channel's `messages`. Mail and messages are
  drafts only. No path has a `.` or `..` segment: the client resolves those before sending, so the path sent would not be
  the one checked (`/calendar/v3/../../gmail/v1/...` is Gmail). The broker checks the path again once its `{name}` places are filled,
  with its %-escapes undone; it refuses a value that is `.`, holds `..`, `/` or `\`, raw or decoded (`%2e`, `%2E%2e`, `%2f`), or
  starts or ends with a space; and it sends only when the URL path the client will send is the one it checked. No
  argument, fixed value or body or query key is `sendUpdates` or `sendNotifications` (any case): a call never asks the service to mail
  people.
- `credential`: the key is one of the person's own OAuth grants, kept under the opaque store name `provider`; the broker adds
  `account` to each request, so no call declares it. Only with `auth: person`, never with `key_header` or `sign_in`.
  `credential.oauth2` says how the grant is made, as data a package may declare:
  - `client` names a client whose id and secret the broker keeps; neither is ever in the brain or a package. The contract lists the
    clients and, per client, its endpoints and the scopes it may name, **enumerated** (an allow-list: a scope not listed is refused).
    Today: `google` (authorize `https://accounts.google.com/o/oauth2/v2/auth`, token `https://oauth2.googleapis.com/token`; scopes
    `calendar.readonly`, `calendar.events.readonly`, `calendar.calendarlist.readonly`, `gmail.readonly`, `gmail.compose` under
    `https://www.googleapis.com/auth/`, and `openid`, `email`, `profile`) and `microsoft` (Graph: Outlook mail and calendar; the
    `common`, `organizations` or `consumers` authorize and token endpoints of `login.microsoftonline.com`; scopes `Mail.Read`,
    `Mail.ReadWrite`, `Calendars.Read`, `User.Read` under `https://graph.microsoft.com/`, and
    `offline_access`, `openid`, `profile`, `email`). So `gmail.send`, `gmail.modify`, `gmail.settings.*`, `gmail.insert`, `chat.*`,
    `calendar.events`, `calendar`, `Mail.Send`, `Calendars.ReadWrite`, `MailboxSettings.*`, `Chat.*` and every `*.Shared` scope
    are refused: no calendar write, since an event written with attendees mails them. Another client or scope is a back-compatible
    widening of the list; the block's shape stays the same.
  - `gmail.compose` and `Mail.ReadWrite` can send a draft a person has written: for them **the call path rule above is the send
    barrier**. A Connection that holds either may still only call paths that do not send.
  - The broker keeps the same allow-list and the deployment's own, per client and per Connection name: the scopes that name may ask
    for and the path prefixes its calls must sit under. A block outside any of them is not run.
  - Two Connections may share a client, each with its own scopes and its own API (Google Calendar and Gmail).
- **No money call in v1** (`money` is always false): declaring one needs the operator's approval and its own caps first.

##, checked here

There is no cookie or session field anywhere: no `auth` kind for one, no argument whose name holds `cookie` or `session` (any case),
every object but `args` is closed (`additionalProperties: false`), and `args` take only the names the call declares (the broker refuses any other). The seal gate
holds this file; a broker or core build that stores a session fails its review.

A published `.vN` is frozen. Back-compatible change: `shared/checks/gates/seal seal` in a reviewed pull request. Breaking: `broker.v2`.

`credential.oauth2`: the receiving side's own check (fits) is stricter than this schema in two places a JSON schema cannot say: an extra authorize
parameter may not be a cookie or session name, and the call named next to `at` must be one of the same body's GET calls, with no
`{name}` places in its path. Everything else in the block is checked the same both ways.
