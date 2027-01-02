# compose

The **Brain** on one machine, by one command: PostgreSQL, the API with its **Worker**, and **Edge**, the one door from outside.

- **Concern:** a **Brain** on one machine.
- **Without it:** whoever has one machine would have to start four programs by hand, each with the right keys and in the right order.
- **With the others:** it starts the image of [deploy](../README.md) and that of [edge](../../../edge/README.md), and does each step by a program in `run/`. A person types its command.
- **Tried alone:** [tests/brain_test.py](tests/brain_test.py) puts a program in the place of Docker that writes down what it is asked. That the containers really come up, it does not show.

## Dana installs it

You need Docker with Compose 2.20 or later (`docker compose version`) and a clone of this repository.

```bash
git clone https://github.com/Vexa-ai/vexa && cd vexa
brain/shared/deploy/compose/brain install you@example.com
```

Whoever proves this address first keeps the **Brain**. The command ends by saying where it answers, `https://localhost:8443` if you name no other
place, and how to sign in. Run again, it starts what stopped and changes nothing that was made.

What it does, in this order:

1. **The keys** are made on this machine, once, in `secrets/` beside this page. Only you can read them, and nothing is sent anywhere. The containers run
   as you, so they can read theirs. The private half of the machine's key is given to no container that keeps running.
2. **The database**: PostgreSQL 17 on a volume of its own, and in it the Brain, by [`run/start database`](../run/start). At a later install the same command
   takes the next steps, or finds nothing to do.
3. **The API**, then **Edge**, whose rules are in its image.
4. **A request** through **Edge**, to see that it answers.

Then two steps are yours:

1. **Sign in** with the address you named, by `./brain signin-link` or with Google. From then on you keep the Brain.
2. **Put in the first Packages**: `./brain packages <folder>...`. It gives the address of a page, and puts them in once you say yes there. Before you signed in it refuses, for nobody keeps the Brain yet. Without any the Brain stands empty:
   it is reached by `/mcp` and the API, and has no page of its own.

## The files

- [brain](brain): **the command**, from the keys to the first request.
- [docker-compose.yml](docker-compose.yml): **what runs**, and which of it holds which key.
- [images.env](images.env): **which images**. A release writes it.
- [google.json](google.json): the form of a service to sign in with, filled in for Google. A cluster takes the same.
- [tests/brain_test.py](tests/brain_test.py): what the command refuses and what it keeps.

`.env` and `secrets/` come with the first install. They are yours, and no newer version touches them.

## Signing in

People come in by a link that you make here and give them, until you name a service. Whoever has a link comes in as its address, so give it to that person alone.

For Google, make an OAuth client of the kind "Web application" with the redirect address `https://<name>[:port]/api/auth/callback/google`, save its secret
in a file, and install again:

```bash
GOOGLE_CLIENT_ID=<id> GOOGLE_CLIENT_SECRET_FILE=<file> ./brain install
```

After that no link is made any more. Any other service by OpenID Connect goes the same way by hand: `<id>.json` and `<id>.secret` in `secrets/brain-signin`,
in the form that [signin](../../../core/api/signin/README.md) tells, then `./brain install`. Who may come in is a **Setting** inside the Brain.

One more line may stand in `.env`, told in [deploy](../README.md): `BRAIN_IDS_FROM`, for a Brain that was moved here.

## A copy

```bash
docker compose exec -T postgres pg_dump -Fc -U postgres brain > brain.copy
BRAIN_IMAGE=<the image in .env> ../run/restore brain.copy
```

The second line tries whether the Brain comes back from it. `secrets/` is not in the copy: without it nobody can read what it closed, and new keys are made.

## A newer version

Make a copy first: a database never goes back. Then bring this same clone forward, `git pull`, and run `./brain install`: it takes the images that `images.env` names, and
the database its next steps. A new clone in another folder has neither `.env` nor `secrets/`, and `install` stops there before it makes other keys.

A newer version of **Packages** comes by the same `./brain packages <folder>...` as the first: it shows what would change, what goes and who gains what, and puts it in with your yes on a page. What people wrote stays; what
cannot be kept is named before you answer.

If the new version is no good: `./brain back`. The whole way back, with the copy too, stands in [deploy](../README.md#the-way-back).

## What is not here

The **Broker**, so no **Connection** to another service; and the confirm page, a host of its own, so what needs a person's yes there is refused, and it is said why. In a cluster it is a part of [the chart](../helm/charts/brain/README.md).

## Doors

### Commands

They stand at the head of [brain](brain), each with what it does, and `./brain help` prints them. A key from `token` acts as that **Account**. `packages` stops where something would be lost.

### Settings

`install` reads them from the environment and keeps them in `.env` for the next time.

| Name | Usual | What it is |
|---|---|---|
| `BRAIN_HOST` | `localhost` | the name people open in the browser |
| `BRAIN_HTTPS_PORT`, `BRAIN_HTTP_PORT` | `8443`, `8480` | the ports on this machine. The second only sends people on, to `https` at its usual port 443: it is of use when the first is 443 |
| `BRAIN_BIND` | `127.0.0.1` | the address they are opened on; `0.0.0.0` lets other machines in |
| `BRAIN_PROXY` | none | the addresses of a proxy in front, as ranges, or `private_ranges` for one on this machine. People then come to `BRAIN_HOST` at its usual port, and what the proxy writes into `CF-Connecting-IP` is who they are |
| `EDGE_CERTIFICATES` | `local` | `local`: **Edge**'s own certificate, which browsers warn about. `public`: from Let's Encrypt |
| `BRAIN_PROJECT` | `brain` | the name of the Compose project. Two Brains on one machine need two names and two folders |
| `BRAIN_PULL` | `missing` | `never`: take only images that are on this machine already |
| `BRAIN_IMAGE_OVERRIDE`, `EDGE_IMAGE_OVERRIDE`, `POSTGRES_IMAGE_OVERRIDE` | none | other images than those of [`images.env`](images.env), which a release writes. Not kept: say them each time |

For a name the world can reach: `BRAIN_HOST`, `BRAIN_HTTPS_PORT=443`, `BRAIN_HTTP_PORT=80`, `BRAIN_BIND=0.0.0.0`, `EDGE_CERTIFICATES=public`. Behind a proxy of your own that has the certificate: `BRAIN_HOST`, `BRAIN_PROXY`; it goes on to `BRAIN_HTTPS_PORT` over https, by the same name.
