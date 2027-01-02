# access: its tests

Only what would show somebody what is not theirs, let them change it, or shut people out. Each runs on a **real, new database** of the stand (`shared/stand/database`) with
made-up people, on a Linux machine with Docker. The rules are in [`core/sql/access`](../README.md).

| File | What holds |
|---|---|
| `access.txt`, played by `access.py` | the whole of access as one story, a case a line: what one has nobody else sees; a **Right** in a **Group** is one on all that stands there, and none comes into a closed one; to see is not to change, nor to read what stood there before, and to change is not to let others in; a shared **Node**; a limit; who sees an **Account**; nothing goes to a stranger, and into «all» only by its **Keeper**; a guest; the **Group** somebody has for themselves; what each key does; time that runs out, and who is told of it; nobody is brought into a **Group** unasked, and whoever joins gives it nothing of their own; a program, a job, a **Grant**, the **Broker**; and a **Group** always has a **Keeper**, also when two leave at once |
| `who_sees.py` | what each person sees and changes is what a plain walk over the links says, for every **Node**, **Fact** and link. The walk stands there and asks nothing of `core/sql`. It knows no limit, no agent and no **Package** |
| `by_hand.py` | answers written by hand about what is hard to come by through a door: an **Account** that has ended, a **Right** that is over, a **Node** in the place of a **Group**; that on an **Account** nobody has more than see but itself, and a person on their agents; who is a guest; and every way in which the last **Keeper** of a **Group** could go, two at once too |
| `must_never.py` | what must never be, asked of the database itself about **Brains** thrown anew in each run. Of each as it lies there: into a closed **Group** nobody comes who was not led in, a limit holds in all that stands in there, an agent has no more than its person, a **Package** never keeps, an agent at a job carries nothing to who could not read it, and who is where is the same answer from both sides. And after each of some acts that somebody does one after another: nobody outside got in, nobody got more than they had, no **Group** lost its last **Keeper**. And what must always be, for a database that opens nothing would pass all of that |
| `invented.py`, `invented.sql` | no tests: they throw a **Brain**, put it in, and let somebody in it try an act. [`every-way`](../../../tests/every-way) takes them too |
| `consent_once.py` | a yes lets in once, also when ten ask at once; what waits for an address goes to whoever proves it |
| `confirmed.py` | an answer and a signature count once, and only by one's own hand |
| `test_signin_rows.py` | a way in leads to one person, and the last one stays; what is used once is used once; a code opens once |

To run one: `core/tests/run --only core/sql/access/tests/access.py`, from `brain/`. It prints what came out otherwise, and gives the number of those.

`must_never.py` needs its three minutes, which it takes by itself. A short run proves little: a rule that let everybody give was met by none of the first 32 walks, and only then by five of 195.
