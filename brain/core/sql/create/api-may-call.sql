-- What the API may do: these functions, these tables, and nothing else. No other file gives core_app a right (all begins closed: database-users.sql).
-- The functions are those marked *API* in the README of each folder, and those of shared/contracts/database: shared/checks/made compares the two.
-- They stand under who gets an answer. The function itself asks who is calling: this list opens no door to somebody it would refuse.
SET ROLE core_owner;

-- ---- Before anybody is signed in: the API itself

-- Who is asking, which form this is, and the files of the panel, which whoever is not signed in yet needs too.
GRANT EXECUTE ON FUNCTION core_form, core_act_as, core_page_file TO core_app;

-- Sign-in: codes, logins that are over, what an address or a key proved, and the ways one Account comes in (`signin`).
GRANT EXECUTE ON FUNCTION
  core_use_once, core_was_used, core_end_login, core_login_ended,
  core_save_code, core_look_at_code, core_approve_code, core_use_code,
  core_account_at, core_account_behind, core_make_person, core_ways_in, core_add_signin, core_end_signin,
  core_came_for, core_waits_at, core_first_keeper, core_note_login, core_note_signed
  TO core_app;

-- ---- Anybody signed in

-- Who I am, whether I do it myself, whether I must sign in again first, and in whose name I write.
GRANT EXECUTE ON FUNCTION core_is_guest, core_in_person, core_sign_in_first, core_my_group, core_my_groups TO core_app;

-- What I may see and change, whether I get what comes live, how far each key goes, and when a Right of mine ended.
GRANT EXECUTE ON FUNCTION
  core_access, core_gets_live, core_keys, core_may, core_has, core_must, core_right_ended, core_rights_given, core_addresses_of
  TO core_app;

-- To find and to read.
GRANT EXECUTE ON FUNCTION
  core_find, core_find_name, core_read_nodes, core_text_at, core_links_of, core_changes,
  core_tally, core_tally_ladder, core_like, core_same
  TO core_app;

-- A Site: what a guest is told beyond that, what its maker is told before they share it, who opened it, and whether a key of its link is given.
GRANT EXECUTE ON FUNCTION
  core_site_news, core_names_linked, core_site_next, core_site_brings, core_mark_misses, core_site_lacks, core_note_opened, core_site_opened, core_is_my_link
  TO core_app;

-- To write: a Node, its names and its end. A text, a link and a Fact are written into the tables below.
GRANT EXECUTE ON FUNCTION
  core_lock_first, core_id_of_key, core_make_at, core_add_name, core_end_link, core_end_node, core_stayed, core_bring_back,
  core_answer_of, core_save_answer, core_note_confirmed
  TO core_app;

-- Groups, those I share with, the programs I let in, a Connection I described myself, and the end of an Account.
GRANT EXECUTE ON FUNCTION
  core_group_of_their_own, core_groups_for_broker, core_closed_groups, core_by_keeper,
  core_invite, core_who_asks_in, core_leave, core_close_group, core_waits_for_me, core_accept, core_decline,
  core_let_program, core_program_works_in, core_programs_of, core_end_program, core_end_grants,
  core_let_broker_read, core_broker_reads, core_broker_reads_no_more, core_end_account, core_may_take_over
  TO core_app;

-- What the Packages brought: Kinds, Tools, links.
GRANT EXECUTE ON FUNCTION
  core_kind_for, core_kind_named, core_packages_at, core_tools_for, core_connections, core_brought,
  core_reaches_others, core_own_collection, core_group_of_collections, core_whose_own, core_declarations, core_link_names, core_give_new_account
  TO core_app;

-- An agent's session and its job, and what was used of a limit.
GRANT EXECUTE ON FUNCTION
  core_new_session, core_session_of, core_open_in, core_waiting_jobs, core_why_waits, core_take_job, core_job_said, core_still_at_it, core_ask_model, core_add_cost, core_job_holder, core_leave_job,
  core_spend, core_used
  TO core_app;

-- To be erased.
GRANT EXECUTE ON FUNCTION
  core_ask_erase, core_take_erase_back, core_erase_of, core_stop_first, core_erase_begin, core_erase_words, core_erase_piece, core_erase_self,
  core_erase_needs_keepers, core_groups_going
  TO core_app;

-- ---- A Keeper of a Group, for that Group

GRANT EXECUTE ON FUNCTION
  core_settings_seen, core_setting_before, core_set_setting, core_install, core_version_of, core_switch_automation, core_last_runs, core_what_stopped, core_trouble, core_run_again
  TO core_app;

-- ---- Only the Worker

-- Automations and their runs. core_still_mine asks nobody who they are: a Step writes for another Account, and the lease proves it. core_living_grants answers
-- the agent, the sign-in and the person themselves too.
GRANT EXECUTE ON FUNCTION
  core_automations_at, core_narrower, core_grants_for, core_moved, core_places_behind, core_living_grants, core_due, core_queue_run, core_claim_run, core_still_mine, core_hold_runs, core_reached,
  core_finish_run, core_try_later, core_give_back, core_place_of, core_save_place
  TO core_app;

-- News, erases that are due, what time brings, and what went wrong with the Worker itself.
GRANT EXECUTE ON FUNCTION core_number_changes, core_changed_nodes, core_erases_due, core_upkeep_parts, core_upkeep, core_tell_trouble TO core_app;

-- ---- The tables

-- The walls (access/walls.sql) say which rows, and the guards say no to a write. Here stand the columns. The others are the database's own: whose a Node is,
-- who may find it, the text before a change. That text is given by core_text_at, to whoever may recall it.
GRANT SELECT (id, body, kind, inside_only, rev, by, ended, at, seq), INSERT (body, inside_only), UPDATE (body, inside_only, rev) ON node       TO core_app;
GRANT SELECT (src, dst, kind, until, by, at, seq), INSERT (src, dst, kind, until), UPDATE (until)                             ON link       TO core_app;
GRANT SELECT (node, id, body, source, by, at, seq), INSERT (node, body, source)                                               ON fact       TO core_app;
GRANT USAGE ON SEQUENCE fact_id_seq, core_seq TO core_app;            -- the usual values of a new row

-- What PostgreSQL works out in the caller's name: for each row that is read, whether they see it, which the walls ask (access/walls.sql); for each that is written, who
-- writes it, the id of a new Node, its Kind, and the words it is found by.
GRANT EXECUTE ON FUNCTION core_may_see, core_may_change, core_recalls, core_fact_seen, core_link_seen, core_means TO core_app;
GRANT EXECUTE ON FUNCTION core_caller, core_new_id, core_json, core_words_of TO core_app;
