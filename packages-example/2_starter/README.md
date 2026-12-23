# Starter

An example package: meetings, people, companies and deals.

| Folder | What it says |
| --- | --- |
| `models/` | what can exist: `Meeting`, `Person`, `Company`, `Deal` with its open, won and lost stages, `KeyConnection` |
| `views/` | the four lists and the four pages |
| `tools/` | what an agent may do for a person |

Everything a person keeps here is theirs alone until they share it.

## Bring in a meeting

An agent connected to the brain does this for the person who asks:

1. `connect_meetings` with the host of a meetings API. It holds the reads it may make and no key.
2. The first `list_my_meetings` answers with a link to the brain's own connect page. The person enters their API key there; the
   credential broker keeps it, and neither the agent nor this package ever sees it.
3. `list_my_meetings` and `read_my_transcript` read as that person. The meetings API decides what their key may read.
4. `save_meeting` keeps one. Saving it again changes nothing.
5. `open_meeting` opens it. Then `update_meeting` replaces its transcript, and `met_in` and `meeting_about` link it to people, deals
   and companies. `open_person` and `open_deal` do the same for the tools that change a person or a deal.

A meetings API with a public address needs no setting. For a gateway that has only an address inside the deployment, the operator
sets the broker's internal gateway address (`core/brain/broker/README.md`).
