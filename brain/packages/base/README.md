# base · what every package shares

Only what must mean the same in every package, by the six aspects each layer manages:

| Aspect | What Base declares |
|---|---|
| Shape | the links About, PartOf (the core's in and owned_by), In, Supersedes, With; Named (name, about, sources); Flow and Connection are words of pkg |
| Access | the audiences, narrow to wide: ThePerson, TheGroup, SharedWith, Everyone |
| Behaviour | the acts that need someone: Erase, Send, Spend, Publish; automations declare their expected interval |
| View | nothing: Base has no Type to draw, and substrate has no page |
| Tools | the tools every agent starts with (Whoami, Search, Open), Rebuild, the one way out of substrate, and Merge, on two records you may change |
| Change | Packages, Installed, and Substrate: the install's record of a record that does not fit, moved one stage per install: substrate → elaborated (a live record supersedes it) → marked for deletion (nothing else links to it) |

The core is `brain/core`, which keeps records, links and facts and decides who sees them; a package is a folder like this one that
says what kinds of records there are; `pkg` in `brain/installer` is the program that puts packages into a brain. All are in this
repository. A record that no longer fits its Type is called substrate here.

`package.py` has every link and `tools/` every tool; the table names the main ones. Beside the packages' tools, the core itself
offers every agent whoami, get_node, get_nodes, find, walk, batch, apply and call_tool (`brain/core/api/tools/generic_tools.py`),
so a text that says "read it with get_node" works on any install. Base is tested with the others, from the
repository's root: `python3 brain/packages/tests/test_packages.py`.
