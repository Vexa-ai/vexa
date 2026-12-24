# guard.v1 · request screening policy as data · UNSEALED (12 Dec 2026), for review

One owner signs the words, another signs where it lives. When both agree it moves to `shared/contracts/guard.v1/` and is sealed there. Its
prose avoids the words in shared/checks/seals/words.json; the door ids repeat brain-api's own paths and the schema uses JSON Schema's `$ref`, so the move needs a
reviewed `shared/checks/gates/seal words` baseline for these files, as the core's other contracts have.

## What it is

One record, the node at the operator's key `operator:guard`, kind `Guard`, trusted only when its current revision was written by the
operator (as `limits.read` does). It tells the screening step in front of brain-api's route table what to refuse, log or
count, door by door. `guard.schema.json` fixes its shape; `default.json` is the first record (every door in shadow); `routes.json` is
every door id brain-api serves, derived from its own tables (`ROUTES`, `ROOT`, `WROUTES`, `CROUTES`, `V1`).
`golden/` holds records the schema must accept and records it must refuse; `shared/checks/gates/contractgoldens` checks them.

## Door ids

| id | for |
|---|---|
| `h:<run>` | a main-origin entry of `ROUTES`; `h:<run>:<path>` when an exact entry serves several paths |
| `v1:<name>` | a `/v1` door, by its contract name |
| `w:<run>`, `c:<run>` | the published-host and confirm origins, same suffix as `h:` |
| `root` | everything the main origin's entries do not name |

## Fields and what they do

| field | meaning |
|---|---|
| `mode` | `shadow`: every refusal is logged as "would refuse" and the request goes on. `enforce`: the doors in `enforce` refuse |
| `ip` | `hint` (the default): the client ip is not proven to come from Cloudflare, so nothing keyed on it ever refuses (per-ip `cap`, bans, `deny`, `clouds`), in any mode; it is logged. `proven`: those follow `mode` and `enforce` |
| `enforce` | the doors that refuse once `mode` is `enforce` |
| `global` | per-ip requests per window for every door, and the flat ban (`ban_hits` refusals in `ban_s`) |
| `exempt` | peers not capped, banned or ua-checked (loopback, worker, credential service); still scanned |
| `doors.<id>.cap` | per-ip requests per window |
| `doors.<id>.total` | requests per window from all callers together: the ceiling in force while `ip` is `hint` |
| `doors.<id>.body_max`, `types` | body size and content types, refused before the bearer check |
| `doors.<id>.trap` | form fields no real client sends |
| `doors.<id>.refusals` | brain-api's own refusals counted per ip: `ban`, `alert` or `log` after `hits` in `per_s` |
| `doors.<id>.use` | per-ip use counted: `ban`, `alert` or `log` |
| `doors.<id>.allow_ip`, `https`, `ua`, `clouds` | ip allow list, https only, browser user agents only, refuse cloud ranges |
| `doors.<id>.scan` | attack scan: `off`, `path` (path, query, headers) or `body` |
| `doors.<id>.skip` | `all`, `scan` or `cap` left out for that door |
| `doors.<id>.flood` | repeat-request detector, alert only |
| `bans` | ban length per group of attack kinds (`probe`: file and path probing; `severe`: injection; `attack`, `flood`) as [hits, seconds] |
| `emergency` | null, or an allow list in force `until` a time |

## Why `ip` starts as `hint`

The public path is Cloudflare, then a Linode cloud front, then the brain's Caddy, then brain-api. Nothing yet proves a request came
through Cloudflare, so `CF-Connecting-IP` can be set by any caller that reaches that cloud front directly. Until the edge requires
Cloudflare's client certificate (chart value `edge.clientIp.trust`), refusing by ip would let a stranger get someone else refused. So
per-ip checks are logged only, and the refusing work is done by what a caller cannot forge (the bearer's subject, the body's own checks)
and by `total`. Turning `ip` to `proven` is one record write by the operator after the edge switch is on.

## Failure mode

An invalid record keeps the last good one; with none, the compiled-in minimum (loopback exempt, probes skipped, shadow, no bans). The
screening step does not stop brain-api from serving: the opposite of `limits.read`, which refuses work on a bad record, on purpose.

## Checks

    python3 validate.py              # schema, default.json, door ids known
    python3 validate.py --tables     # and routes.json equals brain-api's tables (imports core/api/server.py)
    python3 validate.py --write      # regenerate routes.json after an entry or door is added or renamed
