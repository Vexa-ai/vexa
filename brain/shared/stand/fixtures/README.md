# Fixtures

Generated data sets for the tests and the stand, each loaded by its own script and verified by checksum.

Each set has a `VERSION`, which goes up when its data changes and which each load prints, so that a log says which data a run used. A
`CHECKSUM` is what the set must count and hash to after loading, so that a set that changed shows.
