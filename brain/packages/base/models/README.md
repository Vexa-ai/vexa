# base/models

The Types, fact kinds and shapes every package shares.

| File | Declares |
|---|---|
| `named.py` | Named: a record with a name, what it is about and its sources; other packages' Types build on it |
| `group_note.py` | GroupNote: a note about a record that only the writer's group sees (learned_about, note_for_us, next_step_for_us write it) |
| `facts.py` | the fact kinds Learned (learned_for_all), Merged (merge) and Substrate (a record that no longer fits its Type) |
| `installed.py` | Installed: the install's record of one package |
| `view_words.py` | ViewWords: the words one group's own space draws a Type with, over the package's own |
| `shapes.py` | the shapes SidebarEntry and SidebarSection (a package's sidebar), Expect (how often an automation or connection is expected to succeed) and AudienceGets (an audience's group) |
