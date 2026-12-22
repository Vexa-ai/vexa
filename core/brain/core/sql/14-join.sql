-- core/sql/14-join.sql · the two-press join (B6). A `member` link needs change on BOTH ends in one caller
-- (rule 7). When the two rights sit with two people, both press (sign) the same content; brain-api verifies both signatures
-- (core/api/doors.py) and calls this door once. Built 20 Nov 2026, proven by core/api/doors_test.py.
--
-- How it lands WITHOUT lifting any rule: inside one transaction the end's holder `a` grants `b` change on a's end, `b` (now
-- holding change on both ends) adds the member link under the ordinary rules and walls, and `b` gives the temporary grant up.
-- Nobody else ever sees the grant (it lives only inside the transaction); the change record keeps all three acts, stamped by who
-- made each. One press suffices when the same person holds both rights (a = b): then it is the plain member link.
--
-- Trust: the database cannot check Ed25519, so it trusts the API for the presses exactly as it trusts it for core.caller.
-- The door requires that the caller the API set is one of the two signers. OPEN: holding a first press until the second
-- arrives (today the client brings both presses in one call).
SET ROLE core_owner;

CREATE FUNCTION core_join(person uuid, grp uuid, a uuid, b uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); x uuid; y uuid; ok_ab boolean; ok_ba boolean;
BEGIN
  IF me IS DISTINCT FROM a AND me IS DISTINCT FROM b THEN RAISE EXCEPTION 'the caller is neither signer' USING ERRCODE = '42501'; END IF;
  PERFORM set_config('core.caller', a::text, true); ok_ab := public.core_may_change(person); ok_ba := public.core_may_change(grp);
  PERFORM set_config('core.caller', b::text, true); ok_ab := ok_ab AND public.core_may_change(grp); ok_ba := ok_ba AND public.core_may_change(person);
  IF ok_ab THEN x := a; y := b;            -- x holds the person's end, y the group's
  ELSIF ok_ba THEN x := b; y := a;
  ELSE PERFORM set_config('core.caller', me::text, true);
       RAISE EXCEPTION 'the two presses do not hold change on both ends' USING ERRCODE = '42501';
  END IF;
  IF x = y THEN
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSIF EXISTS (SELECT 1 FROM public.link WHERE src = y AND dst = person AND kind = 3) THEN
    PERFORM set_config('core.caller', y::text, true);                       -- y already holds a change grant on the person
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSE
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (y, person, 3);          -- temporary: y may change the person's end
    PERFORM set_config('core.caller', y::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);        -- the member link, by y, under the ordinary rules
    DELETE FROM public.link WHERE src = y AND dst = person AND kind = 3;    -- y gives the temporary grant up
  END IF;
  PERFORM set_config('core.caller', me::text, true);
END$$;
GRANT EXECUTE ON FUNCTION core_join(uuid, uuid, uuid, uuid) TO core_app;
