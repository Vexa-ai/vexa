# Deploy tests

What the scripts one folder up run, inside the image or beside it.

- `worker_test.py`, `account_worker_test.py` and `stubbroker.py`, a broker that calls nothing outside: for `../workercheck.sh`.
- `limits_lockout_test.py`: a wrong limits record does not lock out its own repair. No script runs it: by hand, against a stand of yours.
- `press_stand_test.py` and `pressbroker.py`, the broker's side of a press: for `../presscheck.sh`.
- `brokerconn_stand_test.py`: for `../connstandcheck.sh`.
- `worker_identity_stand_test.py`, `worker_identity_copy_test.py`: the worker's own identity, on a stand of yours or a restored copy.
- `migrate_worker_collections_test.sh`: `../../run/migrate` on a throwaway server, inside the image or a postgres image with the tree at
  `/app`: the worker's collections are made on a fresh install, and an upgrade, on a brain with data, writes no row. No script runs it: by hand.
- `step.sql`: a step used only by `../ops.sh`, never applied to a deployment.

The image is made with this folder in it, so it keeps its place.
