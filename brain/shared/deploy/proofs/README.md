# Proofs

Scripts that show an install works, on throwaway containers or a local cluster, never on a brain anyone uses: the image starts
(`imagecheck.sh`), an install, upgrade and rollback (`prove.sh`, `upgradeproof.sh`), recovery to a point in time (`pitrproof.sh`),
an administrator without superuser rights (`nsucheck.sh`), and the worker and the broker beside it (`workercheck.sh`,
`connstandcheck.sh`, `presscheck.sh`). Each says at its top how to run it. `test/` holds what they run.
