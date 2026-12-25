# Calls

A call's record and its page: before it (a brief), while it runs (the bot's state and the words), and after it (a recap, action
points, people and topics).

| Folder | What it says |
| --- | --- |
| `models/` | what can exist: `Meeting`, `Transcript`, `Brief`, `ActionPoint`, `Topic`, `CallGuests`, `CallText` |
| `views/` | the call's page, an action point's, a topic's, and the two lists |
| `tools/` | what an agent writes about a call; each says the second of the call it came from |
| `practices/` | how a call is prepared, followed, recapped, and how its people are linked |
| `setup/` | the collection and the seeded practices |

It runs nothing by itself: `prep_call` files a prep job, and Meetings files the recap job of a call that ended.
`extract_records`, which sends in a call recorded elsewhere, files it in the person's own Meetings collection, so it needs
Meetings: without it that one tool is refused.

A `Transcript` holds no words: seeing it is the right to read them. A `Brief`, with the goal in it, an `ActionPoint` and
`CallGuests` are records of their own, so sharing a call never shares them. A `Topic` is its maker's own too. A topic, person or
company quotes every call it came up in, so whoever it is shared with reads those quotes, also from calls they do not see.

`Meeting` is also Starter's: a brain has Calls or Starter, and refuses an install of both.
