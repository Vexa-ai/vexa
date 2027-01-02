# proofs

Does an install work? Each script does what Dana would do, on containers that are thrown away, with made-up data, and never on a **Brain** anyone uses. Run them from `brain/`.

- **Concern:** whether an install works.
- **Without it:** the first to try a new image or chart would be Dana, on a **Brain** with people in it.
- **With the others:** it takes the image, the chart and `run/` as they are. [checks/check](../../checks/README.md) runs the first every time and the second with `release`; the third a person starts.
- **Tried alone:** each makes all it needs by itself and throws it away: a database, keys, a cluster. Nothing else has to be there but the tool its line names.

Others may have boxes on the same machine. So each container, network, volume and image that a trial makes is called `brain-trial-<what>-<mark>`, with a mark of its own for each run, and a run takes away
only what has its own mark. That holds for these, for [run/restore](../run/restore), [load](../../load/README.md), the [move](../../../core/move/README.md) and the [tests of the core](../../../core/tests/README.md).

## The files

- [boxes](boxes): **what the boxes of a trial are called**, and which of them it may take away. All the others ask it.
- [rendered_chart.py](rendered_chart.py): **what the chart lays down**, and which values it refuses. It needs helm.
- [imagecheck.sh](imagecheck.sh): **the image makes a Brain** in an empty database, a second start changes nothing, and the API is ready. Then [run/restore](../run/restore) brings it back from a copy, and says no of three
  copies that are not whole. It needs Docker.
- [chart.sh](chart.sh) `[<older tree>]`: **a whole life in a cluster**: an install, a newer version while somebody asks, a newer database refused, the way back. Its cluster stays to be looked at, until `chart.sh down <name>`. It needs Docker, kind and helm, and is run by hand before
  a release, with the tree of the release before. [postgres-local.yaml](postgres-local.yaml) is its database.

Whether *your* database comes back from its copy, only a copy of it can say: try one with [run/restore](../run/restore).

**Not shown by any of them:** coming back to a moment between two copies, which belongs to whoever runs the PostgreSQL server; and the **Broker**, the pooler and **Edge** in a cluster.
