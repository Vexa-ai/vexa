# request

What every call carries with it: who acts, one transaction, a bound on its time, and a refusal in plain words.

## Why it is here

Every other folder makes calls. If each said for itself who acts and how long it may take, one would forget. Here it is said once.

## How it works

```
who, by which right ──> tx ──> one transaction ──> the database decides ──> an answer, or a Refusal
```

For example, `find` for Anna:

```python
with transaction.tx(anna) as c: rows = c.execute("SELECT ...").fetchall()      # the database knows: Anna, a plain session
```

Nothing here decides who may do what. The database is asked, and `errors.py` turns its no into a status and words the caller can act on.

## The tree

```
request/
  README.md            this page
  above.py             What this folder asks of the folders above it
  caller_tokens.py     The signed token that names a caller: made, and checked
  context.py           What is known of the caller for this request's thread: the session's class, its agent and its bounds
  errors.py            A refusal with its status and reason, and the database's own errors said as refusals
  held.py              Requests that go on after their thread has returned: a socket kept for a stream, and an answer that another thread gives later
  postgres.py          The pool of connections, and what a statement waited for
  public_address.py    Whether an address is on the open internet: the one test for every outbound call to a host a caller named
  query.py             The parameters of a request's address: a yes or no, a list of names, a whole number
  statement_times.py   How long each statement took, kept for the counters page
  time_bound.py        Requests under way and the time each may take; a request past its bound is ended
  transaction.py       One transaction as one caller, and the row readers that stand on it
  __init__.py          the folder is a package
```

## What always holds

- A transaction ends whole or leaves nothing, and never outlives its request.
- Only this folder opens a transaction as a caller.

## Run and check it alone

From the folder `brain/`:

```
python3 core/tests/api/run.py request/      # no database
```
