# Sales

A sales desk, as a package alone: deals with companies, each worth so much a month, moving from lead to won or lost.

| Folder | What it declares |
| --- | --- |
| [`models/`](models/README.md) | `Deal` and its `pipeline`: lead, qualified, proposal, won, lost |
| [`views/`](views/README.md) | the Deals list with its bar of stages, a deal's page, the Deals section on a company's page, the Open deals box on the home page |
| [`tools/`](tools/README.md) | add a deal, open one, say who it is with; the pipeline's moves come with it |
| [`tests/`](tests/README.md) | made-up companies and deals, and what each page and tool must give |

It uses Base, the Shell and People: a company and a person are People's. It adds to People's company page and to the Shell's
home page at their extension points, so neither names it.

Who sees a deal: a new deal is seen only by the person who added it, until they share it, one deal at a time. Nothing in this
package shows deals to a team by itself.

It needs People and Jobs beside it (People uses Jobs), so installing it brings People's own automations, collections and group
too. People declares types that Starter declares as well, so it goes on a Brain without Starter: with the one-command install,
`BRAIN_PACKAGES="base shell jobs people sales"` before `install` ([compose](../shared/deploy/compose/README.md)).
