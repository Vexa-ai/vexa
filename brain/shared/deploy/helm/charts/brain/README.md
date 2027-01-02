# The chart

A **Brain** in a Kubernetes cluster: the job that makes the database, the API with its **Worker**, and **Edge**, the one door from outside. If wanted, the **Broker** and a pooler.

- **Concern:** a **Brain** in a cluster.
- **Without it:** whoever has a cluster would write all this by hand, and sooner or later give a pod a key that is not for it.
- **With the others:** it starts the image of [deploy](../../../README.md), each step as a job by a program in `run/`, with the rules of [edge](../../../../../edge/README.md). Whoever runs the cluster installs it.
- **Tried alone:** [rendered_chart.py](../../../proofs/rendered_chart.py) looks at what it lays down and holds what must stay so; it needs helm and no cluster. [chart.sh](../../../proofs/chart.sh) goes through a whole life in a cluster that is thrown away.

```
the internet ──> edge ──> api ──> your PostgreSQL
                   │       │
                   └──> broker (off)
before each release: the job `database`      every half hour: the job `verify`
```

## Install

You need a namespace, a PostgreSQL 17 that the cluster reaches, and a name for the Brain whose DNS you may set. Below the namespace is `brain` and the name `brain.example.com`.

**1. The database.** An empty one, and a user who may make what belongs in it: a superuser, or one who owns the database and has `CREATEROLE`, `CREATEDB`, `BYPASSRLS` and `REPLICATION`.
[`database-users.sql`](../../../../../core/sql/create/database-users.sql) says why. The users of the API are made by the install.

**One server, one Brain.** The four users belong to the whole server, and with them the password of `core_app`. A second Brain on the server of a first one would take its password away, and the first could open no
new connection. So the install refuses it, unless `app.dsn` names the password that `core_app` has there already.

**2. The keys.** Write with an editor one line into a file of your own, `owner.dsn`: how that user reaches the database.

```
host=db.example.com dbname=brain user=brain_owner password=... sslmode=verify-full
```

From it the image makes two Secrets. All else in them is new and random, and nobody sees it. It looks once whether that database holds a Brain already, and then refuses:

```bash
image=vexaai/vexa-brain:<tag>
docker run --rm -i --entrypoint /app/shared/deploy/run/new-keys "$image" < owner.dsn | kubectl create -n brain -f -
rm owner.dsn
```

`brain` is what the API runs with. `brain-admin` holds the owner's line and the private half of the machine's key: only the jobs get it. Whoever may read Secrets in this namespace may do
everything in the Brain. The `encrypting.key` is in no copy of the database: keep the two Secrets where you keep such things.

The server's certificate is checked against the authority in `secrets.dbCa`, a Secret with `ca.crt`. Where the database is on the same private network and has none, write `sslmode=require`.

**3. The values.**

```yaml
image: {tag: <tag>}
edge: {host: brain.example.com}
database: {firstKeeperEmail: you@example.com}    # whoever proves this address first keeps the Brain
secrets: {dbCa: {name: brain-db-ca}}
```

**4. The install.** It ends by saying where the DNS must point, and how you get a link to sign in.

```bash
helm install brain brain/shared/deploy/helm/charts/brain -n brain -f values.yaml --wait
```

**5. The first sign-in.** Open the link with the address you named. From then on you keep the Brain. Until then nobody does, and no **Package** can be put in.

**6. The first Packages.** The Brain stands empty: it answers at `/mcp` and the API, and has no page of its own yet. Make an image from ours with their folders in it, name it in `packages.image` and the folders in
`packages.folders`, and after the first sign-in start the job that waits there:

```bash
kubectl create job -n brain first-packages --from=cronjob/brain-packages
kubectl logs -n brain -f job/first-packages
```

Its log names a page: say yes there, and they go in. Before the first sign-in it says so, and puts in nothing. Later ones come by the [installer](../../../../../installer/README.md).

## Signing in

With `signin.secretName` empty, people come in by a link you make for each of them:

```bash
kubectl exec -n brain deploy/brain-api -- python -B -m core.api.server.command link ann@example.com
```

The confirm page is a host of its own with a sign-in of its own: for it, the same command with `--confirm` at the end.

For a service such as Google, make a Secret with two files for it: `<id>.json`, in the form that [signin](../../../../../core/api/signin/README.md) tells
([Google's](../../../compose/google.json) lacks only the `client_id`), and `<id>.secret`. The redirect address there is `https://<name>/api/auth/callback/<id>`. From then on no link is made. Who may come in is a **Setting** inside the Brain.

## A newer version, and back

```bash
helm upgrade brain brain/shared/deploy/helm/charts/brain -n brain -f values.yaml --wait
helm rollback brain -n brain --wait
```

An upgrade first takes the database forward, by the job, while the old API goes on. If a step fails, it is taken back, the steps before it stay, and the old API goes on. `rollback` brings back the API alone: a database never goes back. It works as long as the older API
can run on the newer database, and `core_form()` says which can. One that cannot never becomes ready, and the newer one goes on answering. The way back with a copy stands in [deploy](../../../README.md#the-way-back).

**Where Argo CD puts the release up**, the version before is one more sync and no rollback: the job of the older image runs as well, finds a newer database and refuses, and the sync stops there. For the way back set
`database.enabled: false` with it, and take it out again with the next version.

A container of the API holds up to `api.poolMax` connections and two more. How many `core_app` may have in all follows from that and is set by the job.

## The Broker

It holds the keys of outside services. [Its page](../../../../../../broker/README.md) says how its image is made and what its own Secrets hold. Its key to the API is made on your machine, good for 15 days, and renewed before that:

```bash
python -B -m core.api.server.command key --for 00000000-0000-0000-0000-000000000003 --what broker --days 15 --into token      # as in core/sql/nodes/caller.sql#core_broker_account
```

It goes under the name `token` into the Secret that `broker.tokenSecretName` names. The command runs in the image with the machine's key, as the job `packages` has it. An **OAuth** client is named in two places, `broker.oauthClients` and `broker.oauthClientsJson`,
and both change in one release: the **Broker** does not start with one of them alone.

## An agent beside it

None is in the chart. One that does the jobs of everybody ([let an agent in](../../../../../README.md#let-an-agent-in)) is a pod of its own in this namespace. It reaches the API past **Edge**, so name its pods in
`networkPolicy.apiIngressFrom`, such as `[{podSelector: {matchLabels: {app: my-agent}}}]`.

## The pooler

For many copies of the API on few connections. It is told on its own ([templates/pooler.yaml](templates/pooler.yaml)), and needs a Secret that you make by hand, named in `pooler.authSecret`:

| File | Holds |
|---|---|
| `dsn` | how the API reaches it: `host=<name of the release>-pooler port=6432 dbname=<the database> user=core_app password=<that of app.dsn> sslmode=verify-full sslrootcert=/run/pooler/ca.crt` |
| `userlist.txt` | one line, `"core_app" "<the same password>"` |
| `tls.key`, `tls.crt` | its key, and its certificate for that host |
| `ca.crt` | who vouches for the certificate |

First a release with `pooler.enabled`, in which it runs unused; then one with `pooler.used`. Back the same way.

## The files

- [values.yaml](values.yaml): **what can be said**, each with a word on what it does. The three things nobody can guess stand on top.
- [templates/](templates/README.md): **one file for each part**, named after it.
- `edge`: the rules of [edge](../../../../../edge/README.md), the same files that are in its image.
- [Chart.yaml](Chart.yaml), [.helmignore](.helmignore): the name of the chart, and what of all this is not laid down.
