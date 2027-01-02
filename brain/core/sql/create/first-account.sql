-- The first Nodes of a new Brain. create runs this once, after all the other files and in the same transaction; no step does it again.
-- Three are the same in every Brain, their ids too: «all», the Group around all others, and the Worker and the Broker, the Accounts the Brain itself acts by.
-- Then the Account that waits for whoever keeps the Brain first.
-- The Worker makes them, past the walls and not past the guards: nobody else is there yet. It does so by itself, so no Right is asked and nobody keeps «all» by having made it.
SET ROLE core_owner;
SELECT core_act_as(account => core_worker_account(), through => 'worker') \g /dev/null
SELECT core_begin_by_itself() AS began \gset

-- The Worker first, for it signs the others; and it stands in «all» once that is there, so everybody sees who it is.
INSERT INTO node (id, body) VALUES (core_worker_account(), '{"kind": "Account", "name": "Worker"}');
INSERT INTO node (id, body) VALUES (core_all_group(), '{"kind": "Group", "name": "all"}');
UPDATE node SET stands = core_all_group() WHERE id = core_worker_account();

-- Each Account writes its own Node: so it is nobody else's.
SELECT core_write_as(core_broker_account()) AS worker \gset
INSERT INTO node (id, body, stands) VALUES (core_broker_account(), '{"kind": "Account", "name": "Broker"}', core_all_group());
SELECT core_write_as(:'worker') \g /dev/null
-- It is no person, so it is in «all» only by this line: there the Connections stand that a Package brings for everybody, and it goes out through no others but a person's own.
INSERT INTO link (src, dst, kind) VALUES (core_broker_account(), core_all_group(), 2);      -- 2 see

-- Who keeps the Brain. No address: a folder is being tried alone, and access need not be there.
SELECT :'address' <> '' AS somebody_will_keep_it \gset
\if :somebody_will_keep_it
  -- An Account waits for this address, and the Setting is its yes to keep «all». Sign-in lets nobody into a Brain without people but whom something waits for
  -- (core_waits_at), and this is what waits. An invitation would end after some days; this holds until somebody keeps «all». The id is kept, not the address.
  SELECT core_set_setting('first_keeper', to_jsonb(core_waiting_account(:'address'))) \g /dev/null
\endif
SELECT core_end_by_itself(:'began') \g /dev/null
