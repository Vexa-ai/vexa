# changes

What is new, in order, and waiting for it.

- **Concern:** whoever waits hears that something changed.
- **Without it:** everybody would ask the database again and again, and two copies of the server would each begin every **Automation**.
- **With the others:** it asks [the database](../../sql/reading/README.md) which **Nodes** changed and what a caller may hear of that, over the connections of [request](../request/README.md), and closes a place
  with a key of [keys](../keys/README.md). [nodes](../nodes/README.md), [connections](../connections/README.md), [guests](../guests/README.md),
  [tools](../tools/README.md), [mcp](../mcp/README.md), [runs](../runs/README.md) and [server](../server/README.md) ask it, by the [Doors](#doors).
- **Tried alone:** `python3 -m unittest core/api/changes/tests/test_*.py`, from the folder `brain`, with no database. Each test says itself what the database answers and what changed; what seals a place is
  the real [keys](../keys/README.md). The look of `listener.py` at the database is not tried here.

## Anna waits for Boris

Boris is about to mark a task as done. Anna has the page open, and Anna's agent waits too, to go on with the next task.
They could ask every second whether it is done. A thousand people who ask every second are a thousand questions a second, nearly all for nothing. So they ask once, and are answered when there is something.

```
1  Anna's agent asks: is this task done?            not yet. The question is kept, and nothing stands still for it     wait.py
2  Boris marks the task                             it is written like any other text                                  (nodes)
3  the change gets its number                       one copy of the server gives them all, so there is one order       leader.py
4  which Nodes changed?                             each copy looks four times a second                                listener.py
5  the agent waits for this one                     it is looked again, as Anna's agent: is it done, may it be seen?   wait.py
6  the agent hears: done, and a place               with the place it asks next time only for what came after          since.py
```

When Boris marks a task that Anna may not see, Anna hears nothing at all, not even that something happened.

## The files

Read these two with care:

- [wait.py](wait.py): **waiting without holding anybody up**. Five thousand may wait in one process, on a few threads.
- [leader.py](leader.py): **which copy of the server leads**, the one that gives the changes their numbers. Two at once would give the numbers twice, and begin every **Automation** twice.

The others are short to understand:

- [since.py](since.py): **what is new for this one**, since the place they had, and in which order.
- [listener.py](listener.py): **which Nodes changed**, asked once for everybody in the process.

## What always holds

- **Never two that lead.** The lead is a lock on one connection straight to the database. Is that connection lent to others on the way, this copy sees it, never leads again and says so.
- **No change is missed.** When the connection breaks, everybody is told to look for themselves; and each is looked for once more at the end of the wait. A break costs time and nothing else.
- **Nobody hears of what they may not see.** They get the empty answer at the end of the wait, as if nothing had happened.
- **Who may see what is judged when somebody looks**, as that caller, and never here.
- **A place is good for one person and one question.** Given to somebody else it opens nothing.
- **Nobody who writes waits for those who read.** Nothing hangs on a write for this.
- **Each is answered once**, also when the process is stopping.

## Doors

This is for whoever writes code that calls these functions. To understand the folder it is not needed.

`caller` is `Caller` of [request](../request/README.md). Whoever waits hands back a `Waits`, and the server answers when it is time:

```python
return wait_for_change([node], 25, look).otherwise({"done": False})
```

| Door | Takes | Gives | Refuses |
|---|---|---|---|
| `since.changes_since` | `caller, place, nodes=None, most=100`. `most`: 1 to `since.MOST`, which whoever asks has looked at. `place`: None begins now, with no changes. `nodes`: a list of ids; None is all the caller sees | `{changes, place, more, all_again}`. A change is `{id, node, body, source, by, at}`, the oldest first. `more`: the answer is full, ask again at once. `all_again`: the place was too old; read everything once, and go on from the new `place`. What the caller may not see is passed over without a word | 400 `invalid`: more than 1000 `nodes`; 400 `other_place`: broken, somebody else's, or for other `nodes`; 401, 503 |
| `since.next_changes` | `caller, place, nodes, most, seconds` | `Waits`, whose answer is the same: at once when there is something, else as soon as there is | the same, at the end of the wait |
| `wait.wait_for_change` | `nodes, seconds, look`. `nodes`: None is any. `look()` gives the answer, or None: nothing for this caller, wait on | `Waits`. `look` is called at once, when one of the **Nodes** changed, and once at the end; so nobody needs to look before | 503 `busy`: more wait than `MOST` |
| `wait.wait_for` | `look, seconds, every=None`. `every`: look at least so often | `Waits`: the same for what is no **Node**, such as words that lie at a service. `wake()` says that something is there | 503 `busy` |
| `wait.WAITING`, `wait.MOST` | | who waits now, and how many may: for the server, which gives nobody all the places | |
| `listener.listen` | nothing | `{on, heard}`: was the last look answered, and how many seconds ago the database last did. The first call starts it | never |
| `listener.follow` | `do(nodes)`. It must come back at once | nothing. `do` hears which **Nodes** changed, None when it cannot be said. It is for what a process keeps and must hear of, such as the installed **Packages** | never. One that fails is written to the log, and the others hear |
| `leader.lead` | nothing | does this process lead. The first call begins to try for it, and without a leading copy nobody hears of any change | never. One that lost the lead says False within a second |

| Of a `Waits` | What it does |
|---|---|
| `then(form, refused=None)` | the answer goes through `form`. A `Refusal` goes through `refused`, if there is one, and then is an answer. A **Tool** and `/mcp` put it into their own form so |
| `otherwise(value)` | what is answered when the time is over and there was nothing. It goes through every `form` too |
| `at_end(do)` | `do` is called once when the wait is over, however it ended |
| `wake()` | look now, from any thread |
| `hand_over(answer)` | for the server alone: `answer(value)` is called once, with the answer or a `Refusal`, and must not wait for a slow client |

`seconds` is at most 25, and nothing when the process is stopping. `look` runs on another thread, opens its own `as_caller` and has the time of a request for itself. A `Refusal` it raises is the answer.

## Its tests

- [test_wait.py](tests/test_wait.py): whoever waits misses no change, is answered once and holds no thread.
- [test_since.py](tests/test_since.py): a place opens only for whom it was given, and what one may not see is not told.
- [test_leader.py](tests/test_leader.py): never two lead.
