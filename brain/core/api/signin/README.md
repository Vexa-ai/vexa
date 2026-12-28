# signin

How a person comes in, stays in, and leaves.

## Why it is here

Everything the brain allows is allowed to somebody. So the first question is always who this is, and the proof must come from a service
that knows them.

## How it works

```
the browser ──> the provider ──> back with a proof ──> who may come in ──> their record ──> a session
```

The person signs in with a service outside, declared as data (`provider.py`). The brain learns who they are, finds their record, and
gives the browser a session. A new person gets what packages declare for every new account (`new_account.py`).

For something that cannot be undone a session is not enough: they prove again that they are here. For example, a person who deletes
themself steps up, and has some days to change their mind. When the days are over the worker erases them.

## The tree

```
signin/
  README.md               this page
  needs_above.py                What this folder asks of the folders above it
  admit.py                Who may sign in: the invited, and anyone when open sign-in is on
  attach.py               A second account at a provider attached to a person already signed in
  binding.py              The one record of a service's user that belongs to a signed-in person, found by a link
  config.py               The settings of the sign-in, read at start, one refusal for each that is wrong
  confirm.py              The page where a person's own press makes an answer theirs
  credentials.py          The record of a person's identity at a provider
  link.py                 A sign-in link the operator prints on the brain's own machine, short-lived and used once
  new_account.py          What a person's first sign-in makes: their person, their group and what it holds
  account_end.py          A person deletes themselves, from their own browser session
  account_end_sweep.py    What happens when a person's own delete is due
  owned_people.py         A person another person signs in for: made, bound and signed in only by its owner
  pair.py                 Pairing a device: its record is taken, and its session sealed
  pair_pages.py           The page and the documents that pair a device
  provider.py             The sign-in providers, as data (OpenID Connect issuers)
  round_trip.py           The way to a provider and back: the state, the claims, and letting the person in
  sealed_values.py        Cookies and codes sealed with the sign-in's own keys
  session.py              A session: the cookie that holds it, and the person it stands for
  step_up.py              A fresh sign-in that opens the operator's own actions for a short time
  __init__.py             the folder is a package
```

## What always holds

- A cookie holds nothing the browser can read or change.
- The confirm origin has a key of its own; the start is refused when it is the session key.
- Where a person goes next, when something of theirs waits for consent, is told by a folder above (`on_signed_in`): this one imports none.

## Run and check it alone

From the folder `brain/`:

```
python3 core/tests/api/run.py signin/      # no database
```

## Also in this folder

- `ended.py` A session ended before its time: a sign-out, the sign-out of the browser that approved a code, an OAuth grant revoked.
