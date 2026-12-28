# The stand's data sets

[`fixtures/`](fixtures/README.md) holds the made data sets: each a generator with a fixed seed, `load.sh` and a recorded `CHECKSUM`.
Tests load one through [`core/tests/fixture.sh`](../../core/tests/fixture.sh), which compares the checksum; the API's stand
(`core/api/stand-up.sh`), `shared/deploy/run/migrate` (`BOOTSTRAP_FIXTURE=1`) and the image load `core-company` directly.

The tests themselves run with [`core/tests/run`](../../core/tests/run.md).
