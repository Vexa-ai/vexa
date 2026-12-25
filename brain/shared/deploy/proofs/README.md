# Proofs

Scripts that show an install works, on throwaway containers or a local cluster with made data, never on a brain anyone uses. Each says at
its top how to run it. Run them from `brain/`.

| Script | What it proves | Needs |
|---|---|---|
| [`rendered_chart.py`](rendered_chart.py) | what the chart renders, and which values it refuses | helm |
| [`capacity.py`](capacity.py) `<values.yaml>...` | the connections those values allow fit the database's limits, with the pooler and without | nothing |
| [`imagecheck.sh`](imagecheck.sh) | the image installs an empty database whose schema equals the seal, a second install changes nothing, and the API is ready | Docker |
| [`nsucheck.sh`](nsucheck.sh) | an administrator without superuser rights can install and upgrade | Docker, git |
| [`recovery.sh`](recovery.sh) | a database comes back to a moment between two backups: what was before is there, what was after is not | Docker |
| [`chart.sh`](chart.sh) | the chart on a cluster: install, upgrade under load, a refused downgrade, rollback | Docker, kind, helm |
| [`ops.sh`](ops.sh) | on the cluster of `chart.sh`: backup and restore, restart, a planted fault found | the same |
| [`workercheck.sh`](workercheck.sh) | two processes of the API run each automation once | Docker, `PKG_SEED` |
| [`presscheck.sh`](presscheck.sh) | a press makes one record in either process and takes its target from the database | Docker, `PKG_SEED` |
| [`connstandcheck.sh`](connstandcheck.sh) | the broker reads the connections only with its one link | Docker, `PKG_SEED` |

Not proven by any script here: a brain under load going through many schema steps and back by one, and an upgrade repairing old
wrong rows (`core/tests/api/records/test_old_data.py` writes and checks them, but nothing runs it across a step).

`PKG_SEED` is a folder of seed records with a `load.py`; it is not in this repository, so the last three do not run from a clone alone.

[`loadloop.py`](loadloop.py) is the load the others run against the API, [`postgres-local.yaml`](postgres-local.yaml) the throwaway
database of `chart.sh`, and [`test/`](test/README.md) what the scripts run.

[`../../checks/check`](../../checks/README.md) runs `rendered_chart.py` every time and `imagecheck.sh` with `check release`;
[`../../checks/nightly`](../../checks/nightly) runs `workercheck.sh`. The other scripts are run by hand.

`imagecheck.sh`, `loadloop.py` and `test/` are copied by path into the image, so they keep their places.

## Run one alone

```
python3 shared/deploy/proofs/rendered_chart.py
```
