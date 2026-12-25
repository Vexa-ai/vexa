# People

People, companies and what is known of them.

| Folder | What it says |
| --- | --- |
| `models/` | what can exist: `Person`, `Company`, where they are (`Country`, `Region`), what they do (`Industry`, `Sector`), their pages and tags, notes and named sources |
| `views/` | their pages and the two lists |
| `tools/` | add, correct, link and research them; each says which source a line came from |
| `practices/` | how a company is researched |
| `automations/` | keep the index from a domain to its company |
| `setup/` | the collections, the record keys and the seeded records |
| `tests/` | the index, and who may read it |

`Person` and `Company` are also Starter's: a brain has one package or the other, and refuses an install of both.

The domain index holds the companies filed in the shared collection `collection:companies`, never one a person keeps for
themselves. Nobody reads the index as shipped: name a package's automations in `DomainIndex.readers` to let them.

Where a person works is a link to a Company, never a text. A picture is kept here as a small copy, so a page asks no other site
for one. A note is its writer's or its group's own; a fact written on a shared record is seen by everyone who sees the record.
