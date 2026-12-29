-- What         a carried base whose counters began again near 1 (the fill left them never called): the five counters that give record,
--              fact, link-half and run numbers start again at 1 000 000 000 000 (10^12), above every number a base of this core holds (a live
--              base holds some ten million), so every row written after the step is the newest by number. change_pos is not moved: the
--              carry makes the stream positions anew, and the counter stands above them
-- Access       nobody sees or changes anything they could not before; no row is written in any table
-- Rehearsal    ALTER SEQUENCE ... RESTART is undone with its transaction: a rehearsal that rolls back leaves every counter where it was.
--              Until the step commits, a write that needs one of these numbers waits for it (no table is locked or read; on bbb the step
--              takes about 100 ms beside twenty writers). A writer that already holds one counter and then asks for another the step
--              holds meets a deadlock: PostgreSQL ends one of the two after deadlock_timeout; the core takes 40P01 as busy and the write
--              is tried again; the step, if it is the one ended, fails whole and the roll stops with nothing changed
-- Way back     none needed: the counters stand higher, every number given stays unique, and the code of step 1 runs on the result.
--              The step runs once, by the ledger: run again by hand after numbers above the start were given, it would give them twice
-- The gap      the numbers given since the switch lie under the carried ones; the room between the carried top and the start takes them
--              in order by a later step. The counts of what was written since the switch are read beside the step, not in it: a step
--              of this kind reads no table and prints nothing
-- from_sql: 82d61fe4d0bc16f6
-- compat_min: 1
SET ROLE core_owner;
ALTER SEQUENCE public.core_seq RESTART WITH 1000000000000;
ALTER SEQUENCE public.fact_id_seq RESTART WITH 1000000000000;
ALTER SEQUENCE public.link_rec_seq RESTART WITH 1000000000000;
ALTER SEQUENCE public.run_seq_seq RESTART WITH 1000000000000;
ALTER SEQUENCE public.run_note_n_seq RESTART WITH 1000000000000;
