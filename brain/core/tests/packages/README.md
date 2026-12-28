# packages

What a release brings, and when it is in force. The rules are in [`core/sql/packages`](../../sql/packages/README.md).
Each test acts as a person through core_app; a brain with «all», an operator and three people, and a release as a package
writes it, come from `lib.py` (`Brain`, `release`).

- `release_look_then_go.py`: a look writes nothing and answers a digest; that digest goes in once; sent again writes nothing; a brain changed since is refused; only the operator releases at «all»
- `release_in_the_way.py`: a release with anything in its way (a taken name, an older version) writes nothing, names every reason at once, and holds back a package beside it
- `version_drops.py`: what a version drops counts for nothing until a version brings it back; people's records stay
- `kind_shapes_writes.py`: a kind in force shapes every create and edit of its records; in warn mode one warning a miss
- `place_holds_below.py`: what is in force at a place holds there and in every place inside it, and nowhere else
- `tools_offered.py`: a person is offered the tools of what is in force where they are; a replaced tool leaves the list
- `release_rights_end.py`: a right a release gave ends with the version that no longer gives it; one given by hand stays
- `declarations_served.py`: what a setup declares is served while it is in force
- `operator_tools.py`: a tool counts as the operators' while one of them wrote its present version
- `release_many_facts.py`: a release that ends a record with very many facts does not read them all
- `made_tables_agree.py`: the setup names a release leaves agree with the setups after every release (`core_setup_name_check()` is 0)
- `name_passes.py`: a kind passes to another package only once the first gave it up; its records stay as they are
- `whose_access.py`: a release says whose access it moves, and that is what people find after it
