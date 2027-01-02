# tests of work

Work is done once, a limit holds, and what a job has read stays in the **Group** it works in. The rules are in [`work`](../README.md). They run on a Linux machine with Docker, each on a new database with `core/sql` up to `work`.

- `runs.txt`, `runs.py`: a run is queued once and had by one Worker; whoever lost it changes nothing; what failed is run again or put aside; a clock loses no slot, and its run goes beside no other of its order; an event stays while a run needs it
- `jobs.txt`, `jobs.py`: which jobs an agent may take and who asked for them; one has it at a time, and the next goes on where it stopped; it works in one **Group**, a chat too while it has the job;
  a job done once more, one whose old texts are gone, and one taken in a chat
- `limits.py`: forty who use one limit at once use no more than there is
