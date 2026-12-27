# access

Who sees and changes what, and who may change that. The rules are in [`core/sql/access`](../../sql/access/README.md).

- `account_in.py`: a new account's record is filed in a shared collection only when nobody gains a right that was not declared
- `account_rights.py`: a change of what every account gets reaches the accounts that are there
- `account_rights_once.py`: what every account gets is given once and only on what sign-in made: an ended right stays ended, a person's own record is left alone, and a first filing that failed is made up for
- `bounded.py`: a session with a time bound acts only on what it was given and passes nothing on
- `consent_once.py`: a consent lets its own person into its own group once, while it holds, before the fill of the consents that hold now, during it and after
- `declared_kept.py`: a declared right stays when nothing names it any more, and the health report counts it
- `decision.py`: one decision for every link: the question and the write agree, for every class of session
- `ended.py`: an ended identity holds nothing; an ended record is not shown to the public
- `expired_grants.py`: a right whose time is up gives nothing from that moment, though its row stays
- `hostile.py`: at 10,000 people, no statement an outsider tries does harm, and the rightful ones work
- `isolation.py`: no door and no shortcut shows or changes another person's records
- `lapse.py`: a right that runs out is on the record of both ends once the worker's clock has run
- `laws.py`: every refusal and every permitted case of the write rules, in plain SQL as the application
- `operator_erase.py`: the operator cannot erase themselves
- `operator_group.py`: the operators' rights are the group's, and only its members change it
- `operator_role.py`: an operator acts as one only when stepped up
- `public.py`: only an operator gives everyone a right
- `rights_readers.py`: the readers of a right's end and of sight marks answer the same from the rows of rights in force as from the change record, for every caller and shape
- `rules_declared.py`: a package's rules come and go with it
- `rules_lifts.py`: a rule opens again exactly what it names
- `rules_on_off.py`: the list of classes whose rules decide is changed by whoever runs the database, by no session
- `rules_shadow.py`: rules that are not switched on change nothing and are only counted
- `saved.py`: an answered write is on the disk; switching that off is refused, but for one route the test records
- `sight_through_permission.py`: sight given through a permission ends with the permission, and only that sight
- `sizes.py`: the size rows are names and numbers only, a call of their own for the report's login, and a part that cannot run says why
- `who_sees.py`: what each person sees is what a plain walk over the links says
