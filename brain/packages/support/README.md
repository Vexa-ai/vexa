# Support

A support desk, as a package alone: tickets from companies, from the moment one comes in until it is solved.

| Folder | What it declares |
| --- | --- |
| [`models/`](models/README.md) | `Ticket` and its stages: new, open, waiting, solved |
| [`views/`](views/README.md) | the Tickets list with its bar of stages, a ticket's page, the Tickets section on a company's page, the Tickets waiting box on the home page |
| [`tools/`](tools/README.md) | add a ticket, open one, say who it is from; the moves come with it |
| [`tests/`](tests/README.md) | made-up companies and tickets, and what each page and tool must give |

It uses Base, the Shell and People, and adds to People's company page and to the home only at their extension points.

Who sees a ticket: a new ticket is seen only by the person who added it, until they share it, one ticket at a time. Nothing in
this package shows tickets to a team by itself.

It needs People and Jobs beside it (People uses Jobs), so installing it brings People's own automations, collections and group
too. People declares types that Starter declares as well, so it goes on a Brain without Starter: with the one-command install,
`BRAIN_PACKAGES="base shell jobs people support"` before `install` ([compose](../shared/deploy/compose/README.md)).
