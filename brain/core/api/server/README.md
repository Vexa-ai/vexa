# server

The process: it starts, listens, and finds the function that answers each call.

## Why it is here

Somebody must know all the parts and put them together. That is this folder, and no other knows it.

## How it works

```
a request ──> the table of routes ──> who is calling ──> the function that answers ──> the answer
```

A path that is not in the table is not served. Every path and who may call it can be read in one place, `routes.py`.

`app.py` lets each part read its settings and starts it. `wiring.py` hands down what a lower folder asks of a higher one.

## The tree

```
server/
  README.md         this page
  app.py            Starts the process: settings, the pool, the listeners and the worker
  caller.py         Who is asking: a token or a session, and what each may reach
  calls.py          What each route answers
  confirm_site.py   The confirm page on its own origin
  counters.py       The logs and counters of this process
  dev_signin.py     The stand-in sign-in of a development stand; off everywhere else
  handler.py        One HTTP request, from its first line to its answer
  outside.py        The real services behind core/api/ports.py: HTTP to the deployment's own services, the open web, Postgres
  page_room.py      The empty room a person's page is shown in, at an address of its own
  ready.py          Whether this process may take requests, and what it says about itself
  routes.py         Every route of the API and of each origin, in one table
  sites.py          The pages: the panel, the installed web pages and the sign-in pages
  waiting.py        Readers that wait for a change hold no thread: one thread keeps them all, and a few read for whoever was woken
  web_paths.py      Which record answers a web address, and the headers its page is sent with
  web_site.py       The operator's own web pages on their own origin
  wiring.py         Hands to each folder what it asks of the folders above it, so that no lower folder imports a higher one
  __init__.py       the folder is a package
```

## What always holds

- Three origins, each with its own port, rows and cookie: the API, the page where a person confirms, and public pages.
- A fault of ours is a 500 that tells the caller nothing; the log has the rest.

## Run and check it alone

From the folder `brain/`:

```
python3 core/tests/api/run.py server/      # no database
```
