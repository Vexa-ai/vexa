# brain

A stand-in **Brain** in memory, for an **Agent** and the installer tried alone.

- **Concern:** a **Brain** for a test that has none.
- **Without it:** an **Agent** could be tried only with a database, a server and a model that costs money, and the installer only with the first two.
- **With the others:** the tests of the installer ask it, and of any **Agent**. It asks the examples of [contracts](../../contracts/README.md), and takes the people, the clock and the model of [stand](../README.md).
- **Tried alone:** its tests put the examples of `api`, `jobs` and `package` to it. Nothing else has to be there.

## An Agent works on it

```
the test    presses a job             Anna asked for it                                   brain.py
the Agent   takes it                  is this key let in here, and is the job free?       brain.py, jobs.py
the Agent   writes, says it is done   does what it says have the form of the contract?    jobs.py
the test    looks                     what became of the job, and what was asked
```

A job is alive here from the taking to its end, because no list of examples can hold beforehand what an **Agent** at work asks. Every other question is answered by the examples of the contract. One that has none stops
the test: whoever needs it writes the example first, and so the other side learns of it.

## The files

- [brain.py](brain.py): **the door**: who asks, may this key come in here, and who answers.
- [jobs.py](jobs.py): **the jobs**, who has each, their **Tools**, and what is heard.
- [tests/](tests): the examples of the contracts `api`, `jobs` and `package`, asked of it: [test_contract_api.py](tests/test_contract_api.py), [test_contract_jobs.py](tests/test_contract_jobs.py),
  [test_contract_package.py](tests/test_contract_package.py).

It does not run the **Tools** of a **Package** and shows no pages. Who may see what it does not know: only the database decides that, and only there it is tried.

Its doors stand in [the page above](../README.md).
