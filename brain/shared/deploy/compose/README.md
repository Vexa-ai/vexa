# The Brain on one machine

One command starts the Brain with Docker Compose: PostgreSQL, the schema install, brain-api and Edge, the web server in front.
It needs Docker with Compose 2.20 or later (`docker compose version`), git, and a clone of this repository.

```bash
git clone -b 1.0 https://github.com/Vexa-ai/vexa && cd vexa
brain/shared/deploy/compose/brain install you@example.com
```

The address names the first operator: the person who installs packages and runs the Brain. When it ends it prints where the Brain
answers, `https://localhost:8443` unless you set another name. Running it again starts what stopped and changes nothing that
was made.

## What it does

1. **Secrets, made here.** Two database passwords and the key pair that signs the Brain's tokens are made on this machine, in
   `secrets/` beside this file (mode 600, readable by you alone), on the first run only. Nothing has a default value and nothing
   is sent anywhere. The containers run as your own user, so they can read them; the private signing key is given to no running service: only the `keys`, `token` and `packages` tools read it, while they run.
2. **PostgreSQL** (`postgres:17`) with one database, `state`, and one login the Brain uses, `core_app`, which may connect to it
   alone. The data is kept in the Docker volume `<project>_pgdata`.
3. **The schema**: `migrate` installs it on the empty database, names you the first operator and prints your person id; on a
   later run it moves the database forward to the image's step, or does nothing.
4. **brain-api** (`vexaai/vexa-brain:<commit>`, the image named in `images.env`), with its worker on.
5. **Edge** answers on `https://<name>:8443` and passes requests to brain-api. Its rules are `brain/edge/Caddyfile` and
   `brain/edge/hosts/` of this clone.
6. It waits until `/readyz` answers through Edge, and prints what to do next.

## Commands

Run them in `brain/shared/deploy/compose/`, where `brain` is (`cd brain/shared/deploy/compose` from the top of the clone).

| Command | What it does |
|---|---|
| `./brain install <address>` | the above; the address is needed the first time only |
| `./brain token [person id]` | a token for the API and `/mcp`, valid one hour; the operator's when no id is given |
| `./brain packages [names]` | installs packages as the operator (those `BRAIN_PACKAGES` names when none are named); `install` does it once by itself |
| `./brain signin-link [address]` | a sign-in link for the browser, valid ten minutes, once; yours when no address is given |
| `./brain status` | what runs, and whether the Brain answers through Edge |
| `./brain stop` | stops everything; the data and the secrets stay |
| `./brain uninstall --yes` | stops everything and deletes this Brain's records, its volumes and `secrets/` |

## Settings

Read from the environment by `install`, and kept in `.env` beside this file for the next runs:

| Name | Default | What it does |
|---|---|---|
| `BRAIN_HOST` | `localhost` | the name people open in the browser |
| `BRAIN_HTTPS_PORT` | `8443` | Edge's https port on this machine |
| `BRAIN_HTTP_PORT` | `8480` | Edge's http port, which sends people on to https; use 80 with 443 |
| `BRAIN_BIND` | `127.0.0.1` | the address both ports are opened on; `0.0.0.0` lets other machines in |
| `EDGE_CERTIFICATES` | `local` | `local`: Edge's own certificate; `public`: Let's Encrypt, for a public name whose ports 80 and 443 reach this machine |
| `BRAIN_PACKAGES` | `base shell starter` | the packages the first install puts on; read at the first install only, and what `./brain packages` installs when no names are given |
| `BRAIN_PROJECT` | `brain` | the Compose project's name; two installs on one machine need two names and two folders |

## The certificate

With `EDGE_CERTIFICATES=local` Edge makes its own certificate, so a browser warns the first time; the API and `/mcp` work the same.
For a name the world can reach, set `BRAIN_HOST`, `BRAIN_HTTPS_PORT=443`, `BRAIN_HTTP_PORT=80`, `BRAIN_BIND=0.0.0.0` and
`EDGE_CERTIFICATES=public`.

## Packages

The first `install` puts on `base shell starter`: the page, people, companies, deals and meetings, the small way to try. For
the full way, or a desk (Sales, Support, Hiring), name the packages before the first install. They need People and Jobs, and
People and Starter declare the same types, so the list holds no `starter`:

```bash
BRAIN_PACKAGES="base shell jobs people sales" brain/shared/deploy/compose/brain install you@example.com
```

The list is read at the first install only. A Brain that has Starter takes no People: for a desk, start a new Brain
(`./brain uninstall --yes`, which deletes this one's records, then `install` with the list).

People and the desks are used signed in: what a person makes is kept in their own account, and a person of another account sees
none of it until they share it. The image that `images.env` names today is older than this text: sign-in by link and records
kept in one's own account come with the next one. Calls' `extract_records`, which sends in a call recorded elsewhere, needs
Meetings, which is not here yet (below): without it that one tool is refused.

## Sign-in

The page needs sign-in. The image that `images.env` names was made before sign-in by link, so with it `install` says the image
has none, and the API and `/mcp` take only the operator's token (below). With an image that has it and no Google client, people
sign in by a link that you print on this machine:

```bash
./brain signin-link ada@example.com
```

The link is valid ten minutes and opens once: the person opens it and presses "Sign in". It reaches them only when `BRAIN_HOST`
is a name their browser can reach and `BRAIN_BIND` opens the port to them; with the defaults it opens only on this machine.

Give a link only to someone you would let in as a member: a person signed in by link may read and write what any member
may, without the limits a person invited from outside has, for as long as sign-in by link is on. You cannot end one such
person's session alone; turning sign-in by link off ends them all. Each address is a person of its own: a link for your own
address is not the operator, who acts by token. Whoever can run commands in this folder, use Docker on this machine or read
`secrets/api` can make a link.

The page has no sign-out button yet. To sign out, the browser sends `POST /api/auth/signout` with its session cookie, and the
session ends at once.

The API and `/mcp` also answer the operator's token from `./brain token` (one hour), for example in an MCP client:

```json
{"mcpServers": {"Brain": {"url": "https://localhost:8443/mcp", "headers": {"Authorization": "Bearer <the token>"}}}}
```

To sign in with Google instead, create an OAuth client of the kind "Web application" with the redirect address
`https://<name>[:port]/api/auth/callback/google`, save its secret to a file, and install again with:

```bash
GOOGLE_CLIENT_ID=<id> GOOGLE_CLIENT_SECRET_FILE=<file> GOOGLE_DOMAINS=<your Workspace domain> ./brain install
```

`GOOGLE_ALLOW` names the addresses of that domain who may sign in (your own by default). Without `GOOGLE_DOMAINS` sign-in is
limited to the Brain's invite list, which a new Brain does not hold yet.

## Beside Vexa's meetings stack

The meetings stack (`make all` at the top of the repository) and the Brain are two Compose projects with networks of their own.
Their ports do not meet: the meetings stack uses 18056 and up, the Brain 8443 and 8480.

## Not here yet

- The credential broker, which lets packages call outside services such as a meetings API with a person's own key. It needs
  sign-in (Google or by link), its own identity in the Brain and the collection of its connections; this install makes none of
  them yet, so the tools that call a meetings API answer that no connection is there.
- An upgrade command: pull the new images, change `images.env`, and run `./brain install` again; migrate moves the schema forward.
