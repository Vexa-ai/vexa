# hosts

One file for each kind of host Edge answers for. Read a file from top to bottom: that is the order in which a request meets it.

| File | On | Its rule |
|---|---|---|
| [`brain.caddy`](brain.caddy) | always | a refuse list; the rest goes on |
| [`confirm.caddy`](confirm.caddy) | `EDGE_CONFIRM=on` | an allow list of five paths |
| [`published.caddy`](published.caddy) | `EDGE_PUBLISHED=on` | pages only; a certificate only when the Core knows the name |
| [`pages.caddy`](pages.caddy) | `EDGE_PAGES=on` | one path, `/`, at every name under one host |

The Broker is optional too: `EDGE_CONNECTIONS=off` in `brain.caddy` leaves its path to the Core.

An optional host has two blocks, `..._on` and `..._off`. The switch names which of the two is taken, so any other word stops the start.

## Run and check it alone

```
../tests/run.sh
```
