# full

Example packages that use every part of the package language, for the installer's tests. `brain/packages` holds the small
examples a new brain starts from; the packages here are larger so that each word of the language has a package that uses it.
They are never installed on a brain a person uses.

- `0_base`: links, audiences, acts, the records an install leaves behind, and the tools every package may count on.
- `1_shell`: the components, colours, words, icons and view catalog a page is checked against. Its `ui` files are stubs.
- `1_connectors`, `1_jobs`: the record kept for an outside service, and work an agent does with the step template that makes it.
- `2_people`, `2_cards`, `2_documents`, `2_wiki`, `2_mail`, `2_calls`, `2_audiences`: lists, pages, flows, seeded records,
  connections with a person's grant, and who gets which package.
- `3_recorder`, `3_spaces`, `3_words`: packages on those: a service connection with a webhook, sharing, one group's own words.

A test reads them as `FULL` from `where.py`.
