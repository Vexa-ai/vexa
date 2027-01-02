# helm

What puts a **Brain** into a cluster by Helm.

- **Concern:** a **Brain** in a cluster.
- **Without it:** whoever has a cluster would write each of its parts by hand.
- **With the others:** the charts start the image of [images](../images/README.md) and its commands of [run](../run/README.md). Whoever installs names the folder of a chart; no other part asks it.
- **Tried alone:** what a chart writes, without a cluster, by `rendered_chart.py` of [proofs](../proofs/README.md); in a small cluster of its own by `chart.sh` there.

It holds one folder: [charts/](charts/README.md).
