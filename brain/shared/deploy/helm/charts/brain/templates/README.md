# templates

What the chart lays down in a cluster, a file for each part. Helm wants them in a folder of this name.

- **Concern:** how each part stands in a cluster: its pod, its rights, its way to the others.
- **Without it:** the chart would be values, and nothing would be laid down.
- **With the others:** they take what is said in [values.yaml](../values.yaml), start the programs of [run](../../../../run/README.md), and lay down the rules of [edge](../../../../../../edge/README.md).
- **Tried alone:** [rendered_chart.py](../../../../proofs/rendered_chart.py) has helm write them out, without a cluster, and looks at what comes.

| File | What it lays down |
|---|---|
| [database.yaml](database.yaml) | the job that makes the database, and takes its next steps before each upgrade |
| [api.yaml](api.yaml) | the API, with its **Worker** |
| [edge.yaml](edge.yaml) | **Edge**, the one door from outside |
| [verify.yaml](verify.yaml) | the job that asks every half hour whether all is well |
| [packages.yaml](packages.yaml) | the job that puts in the first **Packages**. A person starts it |
| [broker.yaml](broker.yaml) | the **Broker**, if wanted. Long, because each thing one may switch on is checked and let through there under one name |
| [pooler.yaml](pooler.yaml) | the pooler, if wanted |
| [networkpolicy.yaml](networkpolicy.yaml) | who reaches whom. Those of **Edge** and of the **Broker** stand with them |
| [_helpers.tpl](_helpers.tpl) | what several of them share |
| [NOTES.txt](NOTES.txt) | what the install says at its end |
