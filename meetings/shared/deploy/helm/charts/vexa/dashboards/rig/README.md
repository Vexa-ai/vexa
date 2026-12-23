# dashboards/rig — render the adoption panel locally

A throwaway Grafana and Postgres that load the dashboard in [`..`](..) on seeded data, to look at a
change to a panel. Not packaged with the chart (`.helmignore`).

| File | What it is |
|---|---|
| `seed_rig.py` | Seeds both databases with the same story `test_stack_adoption_panel.py` asserts on. |
| `dashboards-provider.yaml` | The file-based dashboard provider for this Grafana. In a cluster the Grafana sidecar reads the ConfigMap by label instead. |

## The seeded story

    alice organizes m1, m2 and invites bob + carol
    bob, having only ever attended, later organizes m3 of his own   -> a second invite
    carol attends and never organizes                               -> in the cohort, not converted
    dave organizes m4 from his very first row                       -> never in the cohort
    m5 arrives with no attendee roster                              -> 4 of 5 invites carry one = 80%

    cohort = {bob, carol} · converted = {bob} · second-invite rate = 1/2 = 50.0%

## Run it

From the repository root, on a machine with Docker:

```bash
docker network create adoption-panel-net
docker run -d --name ap-pg --network adoption-panel-net -p 127.0.0.1:33456:5432 \
  -e POSTGRES_PASSWORD=panel -e POSTGRES_USER=panel -e POSTGRES_DB=vexa postgres:16-alpine
docker exec ap-pg psql -U panel -d vexa -c "CREATE DATABASE flows"

D="$PWD/meetings/shared/deploy/helm/charts/vexa/dashboards"
(cd meetings/identity && uv run python "$D/rig/seed_rig.py" \
  "$(git rev-parse --show-toplevel)" \
  postgresql://panel:panel@127.0.0.1:33456/vexa \
  postgresql://panel:panel@127.0.0.1:33456/flows)

docker run -d --name ap-grafana --network adoption-panel-net -p 127.0.0.1:33900:3000 \
  -e GF_AUTH_ANONYMOUS_ENABLED=true -e GF_AUTH_ANONYMOUS_ORG_ROLE=Admin \
  -e GF_AUTH_DISABLE_LOGIN_FORM=true -e GF_USERS_DEFAULT_THEME=light \
  -e VEXA_DB_HOST=ap-pg -e VEXA_DB_PORT=5432 -e VEXA_APP_DB=vexa -e VEXA_FLOWS_DB=flows \
  -e VEXA_DB_USER=panel -e VEXA_DB_PASSWORD=panel -e VEXA_DB_SSLMODE=disable \
  -v "$D/datasource-template.yaml":/etc/grafana/provisioning/datasources/vexa.yaml:ro \
  -v "$D/rig/dashboards-provider.yaml":/etc/grafana/provisioning/dashboards/vexa.yaml:ro \
  -v "$D/adoption-panel.json":/var/lib/grafana/dashboards/adoption-panel.json:ro \
  grafana/grafana:11.3.0
```

Open `http://localhost:33900/d/vexa-adoption-panel`. Remove it all afterwards:

```bash
docker rm -f ap-grafana ap-pg && docker network rm adoption-panel-net
```

## What it does not cover

- **The sidecar.** The rig mounts files; the ConfigMap labels a sidecar watches are checked only
  statically, in `gate:helm`.
- **Volume.** Nine reaction rows. The queries scan `reaction` without an index and cast `subject_refs`
  per row; the rig says nothing about their speed on real data.
