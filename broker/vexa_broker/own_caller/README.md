# own_caller

The routes for a deployment whose own service calls the broker about a person's connections, Git and mail
(`VEXA_CONNECTIONS_ROUTES=own`). A brain and meeting-api call none of them, and a broker of the `brain` or `bots` routes mounts
none of them.

| Here | Why it is here |
|---|---|
| `__init__.py` | mounts the routes of this deployment, the Git and mail hand-outs only when their key is given |
| `broker.py` | the broker with one list of role keys, and the refresh of a connection to Google |
| `models.py` | the request bodies |
| `routes_setup.py` | connections made and given: setup, a custom service's secret or OAuth application, consent, a person's own limits |
| `routes_use.py` | connections used: read mail and calendar, a mail draft, a calendar event, a call to a custom service |
| `routes_git.py` | hands the Git client the tokens and deploy keys kept here |
| `routes_mail.py` | hands the mail sender the password of outbound mail |
| `mail_secret.py` | the operator's command that saves or removes that password |
| `import_git_legacy.py` | the operator's command that copies Git credentials kept in a workspaces volume into the store |
| `providers.py` | Google for these routes: consent, refresh, mail and calendar reads, drafts, one video link for each event |
| `calendar_events.py` | one event made, changed or cancelled |
| `secret_service.py` | one call to a custom service, at the address the person confirmed |
| `service_oauth.py` | the code exchange and refresh of a custom service's OAuth |
| `connection_setup.py`, `setup_schema.py` | what a custom service's setup may say |
| `action_policy.py` | which actions the calling service's administrator allows |
| `refusals.py` | the sentences of this folder that mean "reconnect" |

It uses the broker's own store, door, address checks, mail forms and Google adapters; nothing outside this folder imports it but
`app.py` and `main.py`.

## Who may call

Every call is signed with a role's key (`credential-broker.v1`). Whoever holds a key may do all that its row says.

| Role | Key setting | What it opens |
|---|---|---|
| `agent` | `VEXA_CONNECTIONS_AGENT_KEY_FILE` | a person's connections: list, prepare, read, draft, calendar event, custom-service call, their limits and calendar grants. The gateway's signature over the person must come with it |
| `human` | `VEXA_CONNECTIONS_HUMAN_KEY_FILE` | the same, and what only the person does: save a secret, consent, disconnect, delete |
| `git` | `VEXA_CONNECTIONS_GIT_KEY_FILE` | **hands out** Git tokens and deploy keys; the gateway's signature over the person must come with it. Also its own map of default credentials (ids only) |
| `sensors` | `VEXA_CONNECTIONS_SENSORS_KEY_FILE` | two things: the changes of a calendar a person gave leave for, and it **hands out** the outbound-mail password. Also its own map of default credentials (ids only) |
| `bots` | `VEXA_CONNECTIONS_BOTS_KEY_FILE` | **hands out** saved bot sign-ins, and its own map of default credentials (ids only) |

`agent` and `human` are required. `git`, `sensors` and `bots` are off without their key file: a call signed as that role answers
401, and the Git and mail routes are not there. A Git or bots key equal to another role's refuses the start.

The sensors key therefore opens the mail password too: give it only to a service that may have both. A deployment that saves no
mail password has nothing there to hand out.

## Without the setting

A `brain` or `bots` broker answers a call of one of these routes with one fixed 404, `reason: route_not_served`, that names
`VEXA_CONNECTIONS_ROUTES=own`. It is the same for every caller and is made from the path alone, before a key or a body is looked at.
A broker given such a service's keys (`agent`, `human` or `git` with the `bots` routes, `git` with the `brain` routes) refuses to
start and names the same setting.

## Switch it on

1. Make a key for each role: `openssl rand -hex 32`.
2. Set `VEXA_CONNECTIONS_ROUTES=own` and the settings above, with `VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE`, the public key of the
   gateway that signs for the person.
3. For Gmail and Google Calendar set `VEXA_CONNECTIONS_GOOGLE_CLIENT_ID`, `VEXA_CONNECTIONS_GOOGLE_CLIENT_SECRET` and
   `VEXA_CONNECTIONS_PRODUCT_REDIRECT`.

With Helm: `credentialBroker.routes: own`; the chart makes the keys, `credentialBroker.own.handOuts` names the roles that may be
handed a secret, and `credentialBroker.own.callers` lets your service in. With Compose set the values in `.env` and mount the keys in
an override file. A stack of release 0.15 has these volumes with its keys in them:

```yaml
services:
  credential-broker:
    volumes:
      - connections-agent-key:/run/vexa-connections/agent:ro
      - connections-human-key:/run/vexa-connections/human:ro
      - connections-git-key:/run/vexa-connections/git:ro
      - connections-sensors-key:/run/vexa-connections/sensors:ro
      - identity-public-key:/run/vexa-identity/public:ro
volumes:
  connections-agent-key:
  connections-human-key:
  connections-git-key:
  connections-sensors-key:
```

```bash
VEXA_CONNECTIONS_ROUTES=own
VEXA_CONNECTIONS_AGENT_KEY_FILE=/run/vexa-connections/agent/key
VEXA_CONNECTIONS_HUMAN_KEY_FILE=/run/vexa-connections/human/key
VEXA_CONNECTIONS_GIT_KEY_FILE=/run/vexa-connections/git/key
VEXA_CONNECTIONS_SENSORS_KEY_FILE=/run/vexa-connections/sensors/key
VEXA_CONNECTIONS_IDENTITY_PUBLIC_KEY_FILE=/run/vexa-identity/public/key.pem
```

The state directory and the store key of release 0.15 are read as they are, and that release reads what is written here.

## The operator's commands

Run in the broker's container, with its settings:

```bash
python -m vexa_broker.own_caller.mail_secret put <name>          # the password on stdin; `delete <name>` removes it
python -m vexa_broker.own_caller.import_git_legacy /legacy/.secrets --operator-key-file -
```

The tests are in [`tests/own_caller`](../../tests/own_caller): the routes, who may call each, and the state of release 0.15 read and
written.
