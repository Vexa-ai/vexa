# edge

The door to the internet. Everything that comes from outside comes in here, and goes on to the **API** or to the **Broker**.

- **Concern:** what may come in from the internet.
- **Without it:** the **API** and the **Broker** would stand in the open themselves, and what they ask each other could be asked by a stranger too.
- **With the others:** it passes on to those two, and asks the API one thing: is a published name ours. What is for the inside only stands in [api](../shared/contracts/api/README.md), and `shared/checks/made` compares. No other part asks it.
- **Tried alone:** [tests/run.sh](tests/run.sh) starts the real rules between stand-ins that only say who was asked. It needs Caddy and Python. Its ports are fixed, so it cannot run twice at once on one machine.

It is a program of its own, Caddy, with our rules and nothing added: it stands in the open, and when it falls nothing behind it falls too.

Each folder and each file has one concern, and each rule stands once: [how it is written](../README.md#how-it-is-written).

## Anna opens a note, and a mail service sends a letter

```
Anna's browser ──> https://brain.example.test/v1/node/…     ──> the API
mail service   ──> https://brain.example.test/hooks/hk_1    ──> the Broker
a stranger     ──> https://brain.example.test/readyz        404, answered here
```

What happens to each of the three, and which file does it:

```
1  is it https, and by the name the certificate is for?     else sent to https, or 421              every-host
2  is it larger than anything the API takes?                then 413                                hosts/brain
3  who sent it? The address of the caller is written anew   what they say of it themselves goes     every-host
4  is it for the inside only?                               then 404: the stranger ends here        every-host
5  /hooks/… goes to the Broker, everything else to the API                                          hosts/brain
6  one line in the log                                                                              every-host
```

The **API** answers 404 to what it does not know. So a page that a **Package** brings works at once, and no **Package** is named here.

## The files

- [every-host](every-host): **what holds for everybody who comes**: https, how long a request may take, who the caller is, what the log may hold, and what does not exist from outside. Read it with care.
- [hosts/](hosts/README.md): **a file for each address**: the main one, and three more that are switched on one by one and let through only what they name.

How it is made and tried:

- [image](image) and [main.go](main.go): **the program**, built from its source, for the publisher's own build has older parts with known holes.
- [tests/run.sh](tests/run.sh): **the real rules between stand-ins**. [cases.json](tests/cases.json) says who must answer each request, [send.py](tests/send.py) sends it, behind stand
  [upstreams.caddy](tests/upstreams.caddy), and [logs.py](tests/logs.py) looks for keys in the log. With `--check` the rules are only read.

## What always holds

- Neither the **API** nor the **Broker** has an address outside. They know by the header `CF-Connecting-IP`, which Edge always writes, that something came from there: the contract [api](../shared/contracts/api/README.md) says what.
- No key, no cookie and no question stands in the log, for a question may hold a key. When what stands behind answers with something that is no HTTP, the line of that error quotes it.
- A certificate for a published name is taken only after the **API** said that the name is ours.
- A published site and a shown page do not learn who looks: cookie and key stay here.
- A changed rule is taken within a minute or two, and nobody is cut off. A rule that cannot be read is not taken: the old ones go on, and Edge looks for no more changes until it is started again.
- It runs once, for the certificates have one writer. A new image means some seconds without a door.
- It does not know who is calling, and does not count how often. Behind a load balancer that hides the caller, everybody has the balancer's address.

## Doors

This is for whoever puts it up or writes an address of the **API**.

| Address | Hands on | To |
|---|---|---|
| `brain` | everything but what is for the inside | `EDGE_CORE` |
| | `/hooks/*` | `EDGE_BROKER`, or 404 without one |
| `confirm` | `/r/*`, `/v1/confirm`, `/api/auth/signin/*`, `/api/auth/callback/*`, `/api/auth/link`, `/api/auth/signout` | `EDGE_CORE_CONFIRM` |
| `pages` | `GET /` | `EDGE_CORE_WEB` |
| `published` | `GET` and `HEAD` | `EDGE_CORE_WEB` |

**For the inside only:** `/healthz`, `/readyz`, `/v1/event`, `/v1/may-use/*`, `/v1/model`, `/v1/site`, `/.well-known/vexa-host`. It is the mark `inside` in the contract [api](../shared/contracts/api/README.md), and what only the **Broker** asks;
[`shared/checks/made`](../shared/checks/README.md) compares, the sizes below too.

| It answers itself | When |
|---|---|
| 308 | http |
| 400 | what is asked for is no path |
| 404 | for the inside only, or not among what this address lets through |
| 413 | too large. `brain`: 8 MiB, the largest file, and 256 KB for `/hooks/*`; of anything but a file the **API** takes less, and says so. `confirm`: 8 KB. `pages` and `published`: 1 KB |
| 421 | the certificate was asked for one name and the page for another |
| 503 | nobody answers behind it, tried for five seconds: `away` in the words of the **API**, with `Retry-After` |

**It asks** `GET http://<EDGE_CORE_WEB>/.well-known/vexa-host?domain=<name>` before it takes a certificate for a published name. 200 is yes, anything else is no.

**Settings**, read at the start. It listens on 8080 (http) and 8443 (https).

| Variable | Default | What it is |
|---|---|---|
| `EDGE_HOST`, `EDGE_CORE` | required | the main name, and the **API** behind it, `core:8080` |
| `EDGE_CONNECTIONS`, `EDGE_BROKER` | `on` | whether there is a **Broker**, and where, `broker:8100` |
| `EDGE_CONFIRM`, `EDGE_CONFIRM_HOST`, `EDGE_CORE_CONFIRM` | `off` | the address where a person says yes, and the port of the **API** for it |
| `EDGE_PUBLISHED` | `off` | published sites |
| `EDGE_PAGES`, `EDGE_PAGES_HOST` | `off` | shown pages, and the name above them: another site than `EDGE_HOST`, and the same as `BRAIN_PAGES_HOST` of the **API** |
| `EDGE_CORE_WEB` | `core:8081` | the port of the **API** for both |
| `EDGE_CERTIFICATES` | `public` | `local`: from an issuer of our own, which browsers warn of |
| `EDGE_PROXY` | nobody | the addresses of a proxy in front, as ranges: its word on who the caller is, is believed |

A switch is `on` or `off`; with another word Edge does not start. The one certificate for all shown pages is made outside and lies in `/certificates/pages.crt` and `pages.key`: a public issuer gives
such a one only by a record in the zone of the name, which Edge cannot write.
