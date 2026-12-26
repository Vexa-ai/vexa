# manifests

What the cluster admin applies before Vexa is installed; never part of the chart.

- `outside-services.yaml` — What runs beside Vexa: speech-to-text, Postgres 16, the person's workstation
- `platform.yaml` — The namespaces, the admission rules, closed egress and the deployer's rights, exactly the Role the install guide's *Required permissions* names

`../run.sh` fills the `__X__` placeholders.
