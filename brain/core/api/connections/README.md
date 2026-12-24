# connections

A person's connections to other services, such as their mail or calendar.

## Why it is here

An automation is useful when it can reach a person's calendar, and dangerous when it holds the key. So the core never holds one: it asks
the [Broker](../../../broker/README.md), in that person's name.

## How it works

```
a tool or a run ──> calls.py: whose connection ──> broker.py: signed ──> the Broker judges, and calls ──> the service
```

A person's own key goes round the core:

```
/api/connections/own/<record>         a signed ticket: this person, this record, once, five minutes
/panel/connect/key?ticket=...         the Broker's own page; the key is typed there
/api/connections/own/<record>/done    back: a fact the Broker wrote on the record says whether a key was kept, and for whom
```

For example, an automation needs tomorrow's events. It names the person, their permission and the call `events`. The core signs exactly
that; the Broker checks the signature and the permission, asks the calendar, and gives back the events.

## The tree

```
connections/
  README.md         this page
  above.py          What this folder asks of the folders above it
  assertion.py      The signed statement every request to the credential broker carries: signed and checked here, in one place
  broker.py         The signed calls to the credential broker, and the door records a person's use of a connection leaves
  bytes.py          A call whose answer is a file, passed on as it arrives
  calls.py          A call to a person's service: whose connection it is, whether it may be used, and the call
  feed.py           One open feed per connection and node: the first reader opens it at the broker, later readers join it
  grants.py         How a connection is first made: the press that agrees, who may press, and the shape of a new one
  hooks.py          What a service sends by itself: the check of what came, and who writes it
  names.py          The forms of a connection's, a press's and a call's name, and of an id in a path
  own_apps.py       A service a person connects with their own OAuth app: the page, and the provider's return
  own_keys.py       A record whose service a person reaches with their own key, and the page for both kinds of connection
  own_services.py   A person's own service, reached through the broker: a declared call, a stream or bytes, inside its limits
  press.py          The connect page: consent, the provider's callback, and the answer that files or refuses a grant
  reader.py         Who reads or owns a connection, what a list shows, and what a person picked in it
  server_press.py   The checks on a press and its answer: names, numbers, targets and the posted form
  __init__.py       the folder is a package
```

## What always holds

- One address, one envelope, one key of the core's own with its post-quantum pair. The envelope says by which way the request came: a
  person, their agent, an automation, or the core itself ([what the Broker checks](../../../broker/README.md)).
- Whether a permission holds, and whether a request has the right shape, is the Broker's to judge. The core does not judge it a second time.
- One id, `X-Request-Id`, names the same request in the core's log and in the Broker's.
- The Broker is asked once. Whether to ask again is the caller's choice.

## Run and check it alone

From the folder `brain/`:

```
python3 core/tests/api/run.py connections/      # no database
```
