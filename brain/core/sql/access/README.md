# access

Who sees a **Node**, who changes it, and who decides in a **Group**.

- **Concern:** who may do what with which **Node**.
- **Without it:** every page and every program would decide for itself, and a mistake in one of them would show Anna what is Boris's.
- **With the others:** it reads who is asking and which **Setting** holds from [nodes](../nodes/README.md). Everybody who reads or writes asks it, and nobody decides beside it.
- **Tried alone:** a story in which each line says what must come out, a plain walk that knows nothing of the rules here, and questions of what must never be, asked about invented **Brains** ([tests](tests/README.md)). It needs an empty PostgreSQL with [tables](../tables/README.md) and [nodes](../nodes/README.md).

Each folder and each file has one concern, and each rule stands once: [how it is written](../../../README.md#how-it-is-written).

## One place for the rules

[rules.sql](rules.sql) is the one file where it is decided who may do what, and every other way is forbidden: `shared/checks/one-place-for-rights` fails when another file begins to decide for itself.
Three rules, and all else follows from them:

1. «An Account or a Group has a Right in a Group.» «The Right of a Group is the Right of everybody in it.»
2. «What is set in a Group holds for all that stands in it, and nowhere else.» «Of several Rights the highest counts, of several limits the lowest.»
3. «Into a closed Group no Right comes from outside. A limit does.»

| You want to | Do this |
|---|---|
| know whether the caller may do something | ask `core_may`; to refuse when not, `core_must`; for many **Nodes** at once, `core_access` |
| know it of somebody else | ask `core_has`; for many **Nodes** at once, `core_has_all` |
| see which **Right** an act needs, or how far a key goes, or change it | the lists `core_acts` and `core_keys` in rules.sql. They stand nowhere else, and the behaviour changes everywhere |
| change a rule | change the function in rules.sql that bears its sentence, and the sentence. Nothing else |
| see whether it still holds | `core/tests/run --only core/sql/access`, on a Linux machine with Docker: [what is asked there](tests/README.md) |

### As one formula

My **Right** in a **Group** is the most that comes to me by one of three ways, and no more than the lowest limit: for me, for the **Group**, for the key I came by:

- it was given to me here;
- it was given here to a **Group** I am in;
- I have it in the **Group** around, and this one is open.

What each of the six words is, [the first page](../../../README.md#six-words) says. Of these it holds too:

- An **Account**: «An agent has at most what its person has.» «Who works by itself works in one Group: it sees what stands where everybody in it has a Right, and writes what nobody else sees.»
- A **Right**: a limit says how far somebody goes at most, or everybody in a **Group** that stands there. «The key somebody comes by is a limit too.» Only a person keeps, by their own hand.
- A **Package**: «Where it is put on it works for somebody, and never keeps.»
- A **Collection**: a **Site** shows one to guests. «Into what it shows only a person writes, by their own hand.»

## May Anna see it?

Boris wrote an offer in the **Group** Acme. Anna wants to read it:

```
Anna ── sees ──> Acme <── stands in ── Offer
```

Anna sees it: Anna has the **Right** to see in Acme, and the offer stands there. Anna does not change it: «See reads. Change writes. Keep decides who may do what. Each holds the one before it.»
When Anna loses the **Right** in Acme, the offer is gone for Anna at once. Whoever has no **Right** hears "no such thing", in the same words whether it is there or not.

What stands between « and » on this page is a sentence of rules.sql itself, and `shared/checks/made rights` compares it.

## A write, from the request to the row

```
1  how far does this key go?                 Anna in the browser: to keep. An agent at a job: to change   rules.sql
2  has Anna the Right the act needs?         to give one in Acme: keep, and to see who gets it            rules.sql
3  is it something that can never be?        no                                                           rules.sql
4  the row is written, in Anna's name                                                                     guard.sql
```

Nobody has to ask beforehand whether it would go. The write itself says so, and when not, why.

## Groups, and who keeps one

```
all                    kept by Dana
 └── Acme              kept by Anna and Carl    the Package Support is installed here
      └── Acme Sales   kept by Boris            a lead form is installed here
```

- Carl agreed to keep Acme too: each of the two may do all that the other may.
- Acme Sales is open, so what Anna and Carl have in Acme they have there too, and keep it beside Boris. Were it closed, only those with a **Right** in it would.
- Dana keeps the outermost one, and so the whole **Brain**, as far as nothing in it is closed. That is no other kind of **Account**: Dana installs something for everybody by the same call as Boris does for Acme Sales.
- Boris cannot simply go: «One person always keeps it.»
- A guest is whoever has no **Right** in the outermost one. There is no other mark of it.

## What follows

- **A private note** stands in the closed **Group** of its person.
- **A dismissed colleague** is limited to nothing in the company, once. It holds in every department, in closed ones too, for their agent, and for what they had shared with other **Groups**.
- **When nobody is left in a Group**, for the **Account** of the last one ended or was erased, the limits set there go too: who was limited there may again do what the **Keepers** inside gave them.
- **A contractor** gets a **Group** with you and sees what lies in it. Who was given no **Right** in the whole **Brain** sees nothing of it.
- **Two companies** have a **Group** beside both. A team of each is put into it.
- **A public website** is a **Site**. Whoever is not signed in sees what it shows, and has no **Right** anywhere: so no **Right** given by mistake opens anything to the world. What a bot notes for itself stands in another **Node**.
- **In a Brain that is a service** nobody is seen by being in the whole of it, its **Keeper** neither. Two see each other once both were let into one **Group**.
- **A customer who does not pay** is limited as a whole: what is set for a **Group** around it holds for everybody in there.
- **A Package for all** is put on once, in the outermost **Group**, and works in every **Group** in there. A **Keeper** inside may limit it to nothing.
- **A Tool** that somebody presses is their own hand. It goes as far as they do, and only where its **Package** is put on: one that Sales put on reads nothing of a person's own **Group**.
- **An agent at a job** for Sales does not write what stands in the mail of Anna: it does not see that mail there. To show something elsewhere, a person shares the **Node**.
- **Whoever keeps the Group around a closed one** moves or deletes it as a whole and does not see into it. A person keeps themselves and their agents, for the **Group** of an agent stands in the person's own.
- **Groups stand at most 20 deep in each other**, «all» not counted and a deleted one counted. What stands deeper already stays, and nothing new goes below it.
- **To copy a Group** is no act of its own: it takes see where it is copied from, and change where the copy goes.

## What it costs

- A company cannot look into a department that closed itself. It can switch closing off by a **Setting**, which holds in every **Group** inside.
- The last **Keeper** of a closed **Group** cannot leave before they name another. Until then they stay in it, whether they like it or not.
- A limit is set at once, also for the only **Keeper** of a closed **Group**, in it or in one around it, as long as somebody is left who can lift it. Nobody acts there as its **Keeper** then, until whoever keeps the **Group** the limit is set in lifts it, or the one who is limited names another and goes. So a closed **Group** is best kept by two, or by a **Group**.
- Whoever opens a closed **Group** shows what was written while it was closed.
- Who works by itself carries nothing to people who could not see it, not even where it would do no harm. Into a **Node** of Sales that the whole company sees, an agent that works for Sales does not write: it works for the company then, or a person writes it.
- A **Tool** is no such wall. Somebody who presses one may by it carry from a closed **Group** into an open one, if its **Package** is put on in both: as they could by hand, only that the **Package** says what.
- A limit for a **Group** holds for whoever keeps the one around it too. They can lift it, but not pass it.
- Whoever is not in a closed **Group** does not learn that it is there, whoever keeps the **Group** around does not either. So nobody finds it to ask to be let in: somebody in it has to ask them first. And whoever wants to limit, move or delete it as a whole has to be told by somebody in it which one it is.
- Whoever brings a new version of a **Package** changes **Nodes** they cannot see. So what a version takes out has to stay in the history of the **Node**.

Three things are no matter of **Rights**, and no rule helps against them: somebody who was let in tells it outside, somebody signs in with a stolen password, somebody has the server itself.

## The files

What is decided:

- [rules.sql](rules.sql): **who may do what**, and who sees what. The single source of truth.
- [rights-read.sql](rights-read.sql): what others read of the lines the rules rest on. It decides nothing.
- [sees.sql](sees.sql): **what an Account is**, whose **Group** is whose, and for whom something is done.

Where it is asked:

- [asking.sql](asking.sql): **how the rules are asked before a write**, and the one place that says no.
- [guard-rights.sql](guard-rights.sql): at every write of a link, and of a line the rules rest on.
- [guard.sql](guard.sql): at every write of a **Node**. It also says where a new **Node** stands.
- [guard-facts.sql](guard-facts.sql): **that a Fact stays as it was written**, who may add which, and who may set a **Setting**.
- [walls.sql](walls.sql): **what a statement of the API reaches in a table**. PostgreSQL asks it for every row, also when the statement forgot to ask.
- [locks.sql](locks.sql): **which locks a write takes**, and the list of all there are.

What goes by them:

- [groups.sql](groups.sql): **in which Group somebody works**, who keeps it, and how it is opened or closed.
- [joining.sql](joining.sql): **how somebody comes into a Group**: both sides say yes, and a yes waits.
- [addresses.sql](addresses.sql): **whose an email address is**, and what waits at one until somebody proves that it is theirs.
- [going.sql](going.sql): **how a Right comes to its end**, and what whoever had it is told.
- [who-else.sql](who-else.sql): **who else is there**: whether strangers see something, and who takes over a **Group**.
- [site.sql](site.sql): **what goes out by a Site**. A guest of it sees what its maker sees of what is in it, and nothing else.
- [programs.sql](programs.sql): **what a person let a program do**.
- [grants.sql](grants.sql): **which Grants there are**, what ends with one, and what the **Broker** reads. By a **Grant** the **Brain** goes to an outside service in a person's name.
- [passes.sql](passes.sql): **the ways in**: by what somebody signs in, codes, logins that were ended.
- [signed.sql](signed.sql): **what a person signed**, or pressed on the confirm page.
- [names.sql](names.sql): **a second name for a Node**, and what a name leads to.

Whoever writes a link of the kinds 2, 3, 4, 7 and 11 to 13, `node.stands` or `node.closed` passes the guards of this folder. The table `pass` only this folder fills, and an erase takes out of it.
What lies in what is in [`nodes/inside.sql`](../nodes/README.md). How a **Package** is installed is in [`packages/`](../packages/README.md). What a person takes along when they are erased is in [`erase/`](../erase/README.md).

## What always holds

What the rules do not say, and every function here keeps:

- What could not be worked out is a no. A **Setting** that opens something counts as a no when it cannot be read.
- Why it is a no is told only to who sees all that they asked about.
- Which yes to come into a **Group** counts, and what comes of the two, rules.sql says; each is used up when they come in.
- Something that ends with another is tied by **owned by**. So the meetings an **Automation** brought from Anna's calendar go when Anna disconnects it, and a note that Anna wrote does not. A **Grant** that runs
  out takes nothing along: the meetings stay as they were last known, until Anna connects the calendar again or disconnects it.

## Doors

What others may call, a line for each file. What a door takes, gives and refuses is written over it in the file. A `*` there marks what another file calls, of this folder too. Which of them the API may call stands in
[`create/api-may-call.sql`](../create/api-may-call.sql).

| Doors | File |
|---|---|
| `core_means`, `core_right_of`, `core_still_holds`, `core_groups_around`, `core_at_most`, `core_with_its_person`, `core_is_in`, `core_rights`, `core_seen_from`, `core_rights_on`, `core_has_right`, `core_act_for`, `core_keys`, `core_comes_by`, `core_may_ask`, `core_may_look`, `core_word_counts`, `core_install_counts`, `core_is_guest`, `core_may_invite`, `core_may_ask_one`, `core_in_person`, `core_themselves`, `core_signed_in_now`, `core_works_in`, `core_is_theirs`, `core_person`, `core_done_for`, `core_for_myself`, `core_job_goes_on`, `core_person_allows`, `core_asked_for_it`, `core_askers`, `core_is_counted`, `core_sees`, `core_sees_all`, `core_access`, `core_recalls`, `core_fact_seen`, `core_link_seen`, `core_group_is_named`, `core_hears_of_ends`, `core_is_known_to`, `core_is_quiet`, `core_site_maker`, `core_is_site_link`, `core_in_site`, `core_mark_reaches`, `core_makes_site`, `core_gets_live`, `core_keeps_out`, `core_has`, `core_has_all`, `core_works_there`, `core_may`, `core_may_link`, `core_gives`, `core_yeses`, `core_both_said_yes`, `core_may_say_yes`, `core_may_make`, `core_may_end_of`, `core_may_install`, `core_writes_kind`, `core_reaches_others`, `core_left_without_keeper`, `core_keeper_of_new`, `core_never`, `core_never_there`, `core_is_brains_source`, `core_act_to_say`, `core_never_said`, `core_has_higher_right` | [rules.sql](rules.sql) |
| `core_link_of`, `core_keeps_for_good`, `core_living`, `core_stands_in`, `core_places`, `core_closed_groups`, `core_groups_inside`, `core_deepest`, `core_at_stake`, `core_installed`, `core_is_package_link`, `core_is_decided`, `core_groups_let_in`, `core_rights_written`, `core_rights_that_end`, `core_narrower`, `core_groups_of`, `core_could_be_in`, `core_who_is_in`, `core_who_sees`, `core_all_of`, `core_could_keep` | [rights-read.sql](rights-read.sql) |
| `core_is_account`, `core_is_person`, `core_is_persons_account`, `core_group_of_their_own`, `core_whose_group`, `core_groups_for_broker`, `core_erased`, `core_grant_lives`, `core_job_is_taken`, `core_may_see`, `core_may_change` | [sees.sql](sees.sql) |
| `core_must`, `core_end_link`, `core_must_be`, `core_switched_on`, `core_refuse`, `core_kept_out`, `core_must_see`, `core_must_keep`, `core_setting_place`, `core_places_of`, `core_by_hand` | [asking.sql](asking.sql) |
| `core_outside_event`, `core_settings_seen`, `core_setting_before` | [guard-facts.sql](guard-facts.sql) |
| `core_lock_first` | [locks.sql](locks.sql) |
| `core_by_keeper`, `core_seen_by_keeper`, `core_my_group`, `core_my_groups`, `core_package_holding`, `core_close_group`, `core_accounts` | [groups.sql](groups.sql) |
| `core_must_stay_kept`, `core_name_another`, `core_limits_go`, `core_limits_in`, `core_not_theirs_to_lift` | [guard-rights.sql](guard-rights.sql) |
| `core_invite`, `core_who_asks_in`, `core_waits_for_me`, `core_accept`, `core_decline`, `core_sent` | [joining.sql](joining.sql) |
| `core_addresses_of`, `core_account_at`, `core_waiting_account`, `core_waits_at`, `core_came_for`, `core_first_keeper` | [addresses.sql](addresses.sql) |
| `core_leave`, `core_time_is_up`, `core_right_ended` | [going.sql](going.sql) |
| `core_with_strangers`, `core_why_untaken`, `core_groups_to_hand_on`, `core_left_behind`, `core_groups_alone`, `core_groups_that_end_with`, `core_heirs_of`, `core_limits_left_behind`, `core_could_be_named`, `core_their_groups` | [who-else.sql](who-else.sql) |
| `core_is_my_link`, `core_above`, `core_not_to_show`, `core_comes_into`, `core_shown_in`, `core_in_sites`, `core_ended_above`, `core_mark_misses` | [site.sql](site.sql) |
| `core_let_program`, `core_program_works_in`, `core_programs_of`, `core_end_program` | [programs.sql](programs.sql) |
| `core_living_grants`, `core_end_grants`, `core_broker_reads`, `core_let_broker_read`, `core_broker_reads_no_more`, `core_job_key_until` | [grants.sql](grants.sql) |
| `core_account_behind`, `core_make_person`, `core_make_own_group`, `core_ways_in`, `core_add_signin`, `core_end_signin`, `core_own_or_brain_keeper`, `core_sign_in_first`, `core_use_once`, `core_was_used`, `core_end_login`, `core_login_ended`, `core_save_code`, `core_look_at_code`, `core_approve_code`, `core_use_code`, `core_note_login`, `core_longest_kept`, `core_end_passes` | [passes.sql](passes.sql) |
| `core_note_signed`, `core_note_confirmed` | [signed.sql](signed.sql) |
| `core_add_name`, `core_find_name` | [names.sql](names.sql) |

### How a door refuses

The codes are those of [`core/sql`](../README.md). Only what is particular here:

- `42501`: no such thing, or not for this caller to see. Both get the same words.
- `VX004`: the caller sees it, but may not do this, with the reason. «all» is known to everybody.
- `VX004` with DETAIL `sign_in_again`: allowed, once they sign in again in the browser.
- Either of the two with DETAIL `{"right_ended": time}`: the caller had a **Right** to it, and it ended then.
- `VX006`: I am in several **Groups**, or a name means different **Nodes** in two of them: say which. DETAIL is `{"groups": [id]}`.
- `23514`: what can never be, whoever writes it: the last **Keeper** goes (DETAIL `last_keeper`), a version is not the newest (CONSTRAINT `node_rev`, DETAIL `{"rev": the newest}`).
- `VX007`: the **Account** has ended or was erased, and gets no further than `core_act_as`.

A question does not refuse: without a caller, for an ended one, and for what the caller may not know, it gives the answer that opens nothing.
