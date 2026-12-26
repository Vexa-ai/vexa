# Chart

The generic Helm chart of the state core: API (with its worker thread), broker, edge, pooler and the migrate job.

## Install a brain

You need a Kubernetes namespace, a PostgreSQL 17 server that it can reach, a registry that the cluster can pull from, and a public
address for the brain with TLS in front of it. The commands run at the top of the repository. What they make holds passwords and a
signing key, so it lies in a folder of its own outside the repository, which only you can read (in a new terminal, export `BI` again):

```bash
export BI="$HOME/brain-install"
umask 077; mkdir "$BI"
```

**1. The database.** One database and the login that the API uses. Do this as a role that may create both. The API is the only thing that
gets this login.

```sql
CREATE ROLE core_app LOGIN CONNECTION LIMIT 60;
\password core_app
CREATE DATABASE state;
REVOKE CONNECT ON DATABASE state FROM PUBLIC;
GRANT CONNECT ON DATABASE state TO core_app;
REVOKE CONNECT ON DATABASE postgres, template1 FROM PUBLIC;    -- where the server is yours: core_app reaches this one database only
```

The install itself runs as a second role: a superuser, or one that holds `CREATEROLE`, `CREATEDB` and `BYPASSRLS`, owns the empty
database and created `core_app`.

**2. The image.** It is made from this repository, and refuses to be made from a changed core.

```bash
docker build -f brain/core/Dockerfile --build-arg BRAIN_BUILD=1.0.0 -t registry.example.com/brain:1.0.0 brain/
docker push registry.example.com/brain:1.0.0
```

**3. The keys.** `keygen` writes two pairs, and this install uses the first. `signer.key` signs the tokens that say who is calling, so
whoever holds it can act as anyone: keep it outside the cluster. The brain gets its public half. Keep `signer.mldsa65.key` the same way:
it adds a second signature to a token, for a brain that is told to ask for one. `cursor.key` is one key for all API pods. Python needs
`brain/core/api/requirements.txt`.

```bash
PYTHONPATH="$PWD/brain" python3 -m core.api.request.caller_tokens keygen "$BI"
python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode(), end="")' > "$BI/cursor.key"
```

**4. The Secrets.** Write the two connection strings with an editor, each as one line without a line end, for example
`host=db.example.com dbname=state user=core_app sslmode=require password=...` in `$BI/app.dsn`, and the installing role's in
`$BI/migrate.dsn`. Read from files, no password is in the shell's history.

`sslmode=require` keeps the connection private but does not check whose server answers. To check it, wherever the database is not on
the same private network, write `sslmode=verify-full` in both strings before you make the Secrets: what a string says counts before
what the chart sets. Put the server's authority in a Secret of its own, under the key `ca.crt`, and name that Secret in `secrets.dbCa`
in step 5.

```bash
kubectl create secret generic brain-app --from-file=dsn="$BI/app.dsn"
kubectl create secret generic brain-migrate --from-file=dsn="$BI/migrate.dsn"
kubectl create secret generic brain-signer --from-file=signer.pub="$BI/signer.pub"
kubectl create secret generic brain-cursor --from-file=cursor.key="$BI/cursor.key"
```

**5. The values**, in `$BI/values.yaml`. They name the Secrets and hold none of them.

```yaml
image: {repository: registry.example.com/brain, tag: 1.0.0}
api:
  panelOrigin: https://brain.example.com
migrate:
  firstOperatorEmail: ann@example.com     # the first operator: who runs this brain
secrets:
  appDsn: {name: brain-app}
  migrateDsn: {name: brain-migrate}
  signerPub: {name: brain-signer}
  cursorKey: {name: brain-cursor}
```

Signing in through
Google or another provider is `googleSignin`, off here ([signin](../../../signin/README.md)). With no provider, `signinLink` lets people
in by a one-time link the operator prints in a brain-api pod (`python -m core.api.signin.link <address>`), with its own session key
Secret and epoch. With neither, only a token signed with `signer.key` is let in, and the page signs nobody in. The broker needs one
of the two.

A person signed in by link has a member's standing, without the limits of a person invited from outside, for as long as
`signinLink` is on; one person's session cannot be ended alone, only all of them by turning it off. A link is for people you
would put on an allow-list. A person is made from the address, not from a Google account, so people who signed in with Google
before are new, empty persons after a move to `signinLink`. With `signinLink`, the broker's Gmail and Calendar consent needs
`broker.calendarClient`: the Google sign-in client it otherwise uses is not set.

**6. The install.** The migrate job fills the database first and prints the operator's id. Without `migrate.firstOperatorEmail` helm
stops before anything is made. Point the public address, with its TLS, at the Service `brain-api`, port 8080.

```bash
helm install brain brain/shared/deploy/helm/charts/brain -f "$BI/values.yaml" --wait
kubectl logs job/brain-migrate
```

> migrate: first operator 5f0c... named by ann@example.com

**7. The operator.** Until it is known, the API runs without its worker, which is what runs automations. Put the id in
`$BI/values.yaml` as `api.operator`, then:

```bash
helm upgrade brain brain/shared/deploy/helm/charts/brain -f "$BI/values.yaml" --wait
```

**8. The packages.** An empty brain has no page to open. With `SIGNER_KEY="$BI/signer.key"` and the operator's id,
[install Base, Shell and Starter](../../../../../packages/README.md#install). People can sign in to the page once `googleSignin` or `signinLink` is set.

Then take `$BI` off this machine, the signing key to a place of its own. The installing role's login stays in the namespace, in the
Secret `brain-migrate`: the migrate job uses it at each upgrade, and the verify job every 30 minutes. `secrets.verifyDsn` gives the
verify job another login. To keep no such login there, set `migrate.enabled` and `verify.enabled` to `false` and delete the Secret.
