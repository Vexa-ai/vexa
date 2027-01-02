-- What do Accounts get from Packages?
--
-- A Package at "all" declares what every person starts with (declared.sql):
--   account.new:<key>   {"body", "in"?: [Collection]}   a Node of their own, under the name <key> in their own Group
-- The Node is the person's: it stands in their own Group, and nobody else sees it until they share it. A Node they made themselves under
-- such a name is left as it is; one that was made here is known by a Fact on it: source `signin`, {"kind": "declared", "key"}.
SET ROLE core_owner;

-- * Gives one person all that is declared, and says of each: `given`, `there` already, or `refused: ` and why. One that is refused stops none of the others.
CREATE FUNCTION core_give_new_account(account uuid) RETURNS TABLE (key text, node uuid, said text) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_own_or_brain_keeper(core_give_new_account.account);
  IF NOT public.core_is_person(account) THEN RAISE EXCEPTION '% is no person''s Account, or it has ended', account USING ERRCODE = '23514'; END IF;
  RETURN QUERY SELECT * FROM public.core_give(account);
END$$;

-- * The same for everybody who is here already, at most so many. How many it looked at; 0: all were, since what is declared last changed. How far it got stands in
-- a Fact on "all": {"kind": "given to everyone", "of": <what is declared, hashed>, "after": <the last Account>, "done"}.
CREATE FUNCTION core_give_everyone(most integer) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE declared text; reached jsonb; who uuid; last_one uuid; n int := 0;
BEGIN
  PERFORM public.core_must_be('worker');
  declared := (SELECT encode(sha256(convert_to(string_agg(d.key || d.value::text, chr(10) ORDER BY d.key), 'UTF8')), 'hex') FROM public.core_declared() d WHERE d.key LIKE 'account.new:%');
  IF declared IS NULL OR coalesce(most, 0) < 1 THEN RETURN 0; END IF;
  reached := (SELECT f.body FROM public.fact f WHERE f.node = public.core_all_group() AND f.body->>'kind' = 'given to everyone' AND f.source = 'turn' ORDER BY f.id DESC LIMIT 1);
  IF reached->>'of' IS DISTINCT FROM declared THEN reached := '{}'; END IF;
  IF reached ? 'done' THEN RETURN 0; END IF;
  FOR who IN SELECT a.account FROM public.core_accounts((reached->>'after')::uuid, most) a LOOP
    IF public.core_is_person(who) AND public.core_has(who, 'see', public.core_all_group()) THEN PERFORM public.core_give(who); END IF;
    last_one := who; n := n + 1;
  END LOOP;
  INSERT INTO public.fact (node, body, source) VALUES (public.core_all_group(),
    jsonb_strip_nulls(jsonb_build_object('kind', 'given to everyone', 'of', declared, 'after', last_one, 'done', CASE WHEN n = 0 THEN true END)), 'turn');
  RETURN n;
END$$;

-- ---- The giving

-- Each thing in a part of its own, so that a refusal undoes that one alone. The person signs: the laws judge it as theirs.
CREATE FUNCTION core_give(account uuid) RETURNS TABLE (key text, node uuid, said text) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE before uuid := public.core_write_as(account); own_group uuid := public.core_group_of_their_own(account); d record; made boolean; n int;
BEGIN
  FOR d IN SELECT split_part(x.key, ':', 2) AS name, x.value FROM public.core_declared() x WHERE x.key LIKE 'account.new:%' ORDER BY x.key LOOP
    key := d.name; node := NULL; n := 0;
    BEGIN
      IF own_group IS NULL THEN RAISE EXCEPTION 'this person has no Group of their own' USING ERRCODE = '23514'; END IF;
      SELECT m.id, m.created INTO node, made FROM public.core_make_at(d.name, (d.value->'body')::text, own_group) m;
      IF made THEN INSERT INTO public.fact (node, body, source) VALUES (core_give.node, jsonb_build_object('kind', 'declared', 'key', d.name), 'signin'); END IF;
      IF made OR public.core_was_given(node) THEN n := public.core_file_given(node, d.value->'in'); END IF;
      said := CASE WHEN made OR n > 0 THEN 'given' ELSE 'there' END;
    EXCEPTION WHEN insufficient_privilege OR check_violation OR foreign_key_violation OR unique_violation OR SQLSTATE 'VX004' THEN
      said := 'refused: ' || CASE SQLSTATE WHEN '23514' THEN 'it does not fit' WHEN '23503' THEN 'what it names is not there' ELSE 'not allowed' END;    -- the message may name what they do not see
    END;
    RETURN NEXT;
  END LOOP;
  PERFORM public.core_write_as(before);
END$$;

-- Made here, and not by the person themselves; and it lives.
CREATE FUNCTION core_was_given(node uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact f JOIN public.node n ON n.id = f.node AND n.ended IS NULL WHERE f.node = $1 AND f.source = 'signin' AND f.body->>'kind' = 'declared') $$;

-- Files it in the Collections that the Package names and the person may not change: so the Brain does it by itself. It gives nobody anything, for what lies in a Collection is
-- seen where it stands. How many it filed.
CREATE FUNCTION core_file_given(node uuid, places jsonb) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE place uuid; by_itself boolean; n int := 0;
BEGIN
  FOR place IN SELECT x::uuid FROM jsonb_array_elements_text(CASE WHEN jsonb_typeof(places) = 'array' THEN places END) x WHERE pg_input_is_valid(x, 'uuid') LOOP
    CONTINUE WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = core_file_given.node AND l.dst = place AND l.kind = 5);
    IF NOT EXISTS (SELECT 1 FROM public.node c WHERE c.id = place AND c.kind = 'Collection' AND c.ended IS NULL) THEN RAISE EXCEPTION 'no such Collection' USING ERRCODE = '23514'; END IF;
    by_itself := public.core_begin_by_itself();
    INSERT INTO public.link (src, dst, kind) VALUES (node, place, 5);
    PERFORM public.core_end_by_itself(by_itself);
    n := n + 1;
  END LOOP;
  RETURN n;
END$$;
