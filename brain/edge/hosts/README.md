# hosts

The addresses from outside, a file for each. What holds for all of them stands beside this folder, in [every-host](../every-host), which takes these files in.

- **Concern:** what each address lets through, how large it may be, and to whom it goes.
- **Without it:** one rule would have to do for all, and a page that somebody wrote would stand at the address where a person says yes.
- **With the others:** every-host takes them in, and [the chart](../../shared/deploy/helm/charts/brain/README.md) lays down the same files. They name the addresses of the API, and [`shared/checks/made`](../../shared/checks/README.md)
  compares them with the contract [api](../../shared/contracts/api/README.md).
- **Tried alone:** each but the first is switched on by itself. `tests/run.sh` of [edge](../README.md) asks all four.

| File | The address | It lets through |
|---|---|---|
| [brain](brain) | **the main one**, for people, agents and services that send events. Read it with care | everything but what is for the inside: what it does not know the API answers with 404 |
| [confirm](confirm) | **where a person says yes** to what a program asked. One of its own, so no page of the **Brain** can press the button for them | what it names |
| [pages](pages) | **where a page that somebody wrote is shown**, each at one of its own, so its script reaches nothing of the person who looks | reading the page |
| [published](published) | **sites that somebody published** under a name of their own | reading them |
