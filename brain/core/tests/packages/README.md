# packages

What a release brings, and when it is in force. The rules are in [`core/sql/packages`](../../sql/packages/README.md).

- `adopt.py`: a record written outside apply is taken into a release only when its package, its kind and every writer say so
- `any_depth.py`: what is put in force at a place holds there and in every place inside it, however deep, and nowhere else
- `one_setup_drops.py`: a Kind, a Gate, a tool and a declaration that a version drops count for nothing until a version brings them back, whether the package keeps one Setup or not
- `one_setup_sight.py`: a package that keeps one Setup gives the same people sight and rights as one that makes a Setup for each version
- `release_rights_back.py`: a change right a release gave stands in a row and ends with the release at that place that no longer gives it, whether the record goes, stays or comes back; a right given by hand stays, even in the release's own transaction; the look costs the same at 30 and 300 versions
- `release_rights_places.py`: one package at «all» and in a group, each giving a right on its own place's record: a new version,
  a drop, a return and the end at one place move nothing at the other, both ways round
- `places_apart.py`: an install at one place holds up nobody and changes nothing for a neighbour; a place that is moved or ended
- `rows_take_back.py`: what a release ends, replaces or is refused leaves the same records, rights, filings, kinds and names from the rows as from the history
- `rows_read.py`: the readers of an install answer from the rows of names and hands as from the history, before and after the fills
- `link_log_read.py`: an install answers the same from the log of ties as from the link halves, and one record's filing events cost the same pages at ten times their history
- `declarations.py`: what a setup declares is served while it is in force; one setup for a key
- `install_landing.py`: a setup is put in force for everyone only inside an operator's install
- `kinds.py`: a kind in force shapes every write of its records
- `land_one_read.py`: several kinds put in force together read the records once
- `land_scan.py`: putting a refusing kind in force names only misses the caller may see
- `operator_tools.py`: a tool counts as the operators' when one of them wrote its present version
- `release_asks_once.py`: an install asks each record once whether it fits a new kind, and answers what it did when it asked twice (`fit_asked_twice.sql`); the functions it came with keep their owner and rights (`release_before.sql`)
- `release_checks.py`: a release goes in when nothing stands in its way, and says everything that does
- `release_misfit_share.py`: a write in one call stops when more than a tenth of a kind's records do not fit, those nobody may mark too
- `release_bound.py`: how long a release may take, and what waits beside it: nothing a client or an automation writes meanwhile is lost.
- `release_many_facts.py`: a release that ends a record with a great many facts does not read them all.
- `release_right_through_group.py`: a right that its holder has as a member of a group, on a record in that group's key space, is not given a second time
- `name_passes.py`: a kind or a tool passes to another package of the same place once the first has given it up, and its records stay as they are
- `kinds_asked_once.py`: what lies in a collection of a package is not asked for its kinds again as the collection goes into the next setup
- `release_whole.py`: a release compared as a whole gets the answer it got record by record (`release_one_by_one.sql`)
- `release_written.py`: a release written in one call leaves what the API's record by record write leaves
- `release_written_before.py`: a version that was written and never came into force does so with the next install, which says it first, with whatever others filed in it
- `setup_conformance.py`: only what a live setup holds runs; a refused install writes nothing
- `setup_end.py`: a setup in force for everyone is ended and brought back by an operator only
- `setup_land.py`: an ended setup does not come into force; ending one and putting it in force wait for each other
- `tool_offer.py`: the tools a caller is offered are the ones a search of every text finds (`tools_by_text.sql`), and that search is not made
- `tool_removal.py`: an ended or replaced tool leaves the list
- `tools_moved.py`: the database knows when the list of tools may have changed
- `whose_access.py`: whose access an install moves is what every person finds before and after it
