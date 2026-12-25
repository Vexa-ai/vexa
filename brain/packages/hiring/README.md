# Hiring

A hiring desk, as a package alone: candidates for open roles, from the first contact to hired or declined, with their next interview.

| Folder | What it declares |
| --- | --- |
| [`models/`](models/README.md) | `Candidate` and the stages: applied, screen, interview, offer, hired, declined |
| [`views/`](views/README.md) | the Candidates list with its bar of stages, a candidate's page, the Next interviews box on the home page |
| [`tools/`](tools/README.md) | add a candidate, open one, plan their next interview (`plan_interview`), say which person they are; the moves come with it |
| [`tests/`](tests/README.md) | made-up candidates, and what each page and tool must give |

It uses Base, the Shell and People, and adds to the home only at its extension point.

Who sees a candidate: only the person who keeps them. Nothing in this package shows candidates to a team by itself.

It needs People and Jobs beside it (People uses Jobs), so installing it brings People's own automations, collections and group
too. People declares types that Starter declares as well, so it goes on a Brain without Starter: with the one-command install,
`BRAIN_PACKAGES="base shell jobs people hiring"` before `install` ([compose](../shared/deploy/compose/README.md)).
