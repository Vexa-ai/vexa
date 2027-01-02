# measured

How long a **Brain** takes when a thousand people are there at once, and how long each kind of write takes alone. It is what `how-quick` of [load](../README.md) does.

- **Concern:** the figures, and the bound that each must keep.
- **Without it:** a version that made every write twice as slow would be met first by the people.
- **With the others:** `how-quick` starts it. [brain.py](../brain.py) gives it a **Brain**, [writer.py](../writer.py) writes for it, and it goes by nothing of [answers](../answers/README.md).
- **Tried alone:** with a tree and Docker, and nothing else. No test holds it: a run of it is the trial.

`command.py` runs on the machine itself, all else beside the **Brain**.

| File | What it does |
|---|---|
| [reads.py](reads.py), [writes.py](writes.py) | **what is asked and written**, and beside each the bound that 95 of 100 must keep. Read these first |
| [made.py](made.py) | **the data**, the same rows for the same size, each written by the person whose it is |
| [crowd.py](crowd.py) | **many people at once**: everybody keeps a page open, and asks and writes |
| [arrivals.py](arrivals.py) | each request begins when it is due, and its time counts from then |
| [statements.py](statements.py) | **which statement took longest** in a write |
| [command.py](command.py) | from a tree to the table of figures |
