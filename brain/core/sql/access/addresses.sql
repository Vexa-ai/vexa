-- Whose an email address is. Behind one that somebody was invited by is an Account. Nobody has proved the address yet: then that Account waits, and whoever proves it gets what it was asked.
--
-- Whoever invites an address hears the same, whether somebody here has it or not, and until they come in the lists tell the address that was typed, and never the Account behind it. So
-- by which address it was done is kept, as the key of its row in pass.
SET ROLE core_owner;

-- As it is compared: in small letters. NULL: it is none.
CREATE FUNCTION core_address(address text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT folded FROM lower(btrim($1)) folded WHERE length(folded) <= 320 AND folded ~ '^[^@[:space:][:cntrl:]]{1,64}@[a-z0-9-]+(\.[a-z0-9-]+)+$' $$;

CREATE FUNCTION core_address_key(address text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT encode(sha256(convert_to('address:' || public.core_address($1), 'UTF8')), 'hex') $$;

-- The address of this Account: the newest that its sign-in proved, as the Fact on it says, while nobody else has it. Nobody but the Brain speaks as a sign-in (guard-facts.sql). NULL: none.
CREATE FUNCTION core_address_proved(account uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT said.address FROM (SELECT f.body->>'address' AS address FROM public.fact f WHERE f.node = $1 AND f.source = 'signin' AND f.body->>'did' = 'address_proved' ORDER BY f.id DESC LIMIT 1) said
   WHERE NOT EXISTS (SELECT 1 FROM public.pass p WHERE p.key = public.core_address_key(said.address) AND p.account <> $1) $$;

-- * The addresses of these, as far as the caller sees them. Who has none is left out.
CREATE FUNCTION core_addresses_of(people uuid[]) RETURNS TABLE (account uuid, address text) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY SELECT s.id, its.address FROM public.core_sees($1) s CROSS JOIN LATERAL public.core_address_proved(s.id) its(address) WHERE its.address IS NOT NULL; END$$;

-- * Whoever proved this address last, for the API: a command on the machine names a person so. NULL: nobody has, though something may wait there.
CREATE FUNCTION core_account_at(address text) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('signin');
  RETURN (SELECT one FROM public.core_who_has(public.core_address_key($1)) one WHERE NOT public.core_is_waiting(one));
END$$;

-- * The Account of this address, and one is made that waits when there is none. It asks nobody who is calling, and tells nobody whether it was there.
CREATE FUNCTION core_waiting_account(address text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE folded constant text := public.core_address(address); hash constant text := public.core_address_key(address); one uuid; by_itself boolean;
BEGIN
  IF folded IS NULL THEN RAISE EXCEPTION 'this is no email address' USING ERRCODE = '22023'; END IF;
  PERFORM public.core_hold_pass(hash);
  one := public.core_who_has(hash);
  IF one IS NOT NULL THEN RETURN one; END IF;
  by_itself := public.core_begin_by_itself();
  one := (SELECT made.id FROM public.core_make_account(NULL, '{"kind": "User"}') made);
  PERFORM public.core_end_by_itself(by_itself);
  INSERT INTO public.pass (key, account, until, said) VALUES (hash, one, 'infinity', jsonb_build_object('address', folded, 'waits', true))
  ON CONFLICT ON CONSTRAINT pass_pkey DO UPDATE SET account = excluded.account, until = excluded.until, said = excluded.said;     -- it was of an Account that has ended
  RETURN one;
END$$;

-- Does this Account wait for somebody to prove its address.
CREATE FUNCTION core_is_waiting(account uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.pass p WHERE p.account = $1 AND p.said ? 'waits'); END$$;

-- Does the Brain itself wait for this one, to be its first Keeper: as long as nobody keeps it (create/first-account.sql).
CREATE FUNCTION core_brain_waits_for(account uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN coalesce(public.core_setting('first_keeper') = to_jsonb($1), false) AND EXISTS (SELECT 1 FROM public.core_left_without_keeper(ARRAY[public.core_all_group()])); END$$;

-- Until when something waits here: an invitation, or the Brain itself. NULL: nothing does.
CREATE FUNCTION core_waits_until(account uuid) RETURNS timestamptz LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN CASE WHEN public.core_brain_waits_for($1) THEN 'infinity' ELSE (SELECT max(y.until) FROM public.core_yeses($1) y WHERE y.by_group) END; END$$;

-- Looks whether it has anything to wait for, and until when. When it has nothing, it is over.
CREATE FUNCTION core_wait_on(account uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE last timestamptz;
BEGIN
  PERFORM public.core_hold_pass((SELECT p.key FROM public.pass p WHERE p.account = $1 AND p.said ? 'waits'));      -- something may be given to it just now
  IF NOT public.core_is_waiting($1) THEN RETURN; END IF;
  last := public.core_waits_until($1);
  IF last IS NULL THEN PERFORM public.core_account_over($1, 'nothing_waits');
  ELSE UPDATE public.pass p SET until = last WHERE p.account = $1 AND p.said ? 'waits'; END IF;
END$$;

-- * Does something wait for this address, so that whoever proves it is let in.
CREATE FUNCTION core_waits_at(address text) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE one constant uuid := public.core_who_has(public.core_address_key(address));
BEGIN
  PERFORM public.core_must_be('signin');
  RETURN public.core_is_waiting(one) AND public.core_waits_until(one) IS NOT NULL;
END$$;

-- * Whoever signed in proved this address: it is theirs, and so is what waited for it, and waits on for their yes. An address goes from
-- one person to the next, as when a mailbox does. 23505: somebody else still comes in by it.
CREATE FUNCTION core_came_for(address text, account uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE one constant uuid := account; folded constant text := public.core_address(address); hash constant text := public.core_address_key(address); other uuid;
BEGIN
  PERFORM public.core_must_be('signin');
  IF public.core_is_person(one) IS NOT TRUE OR public.core_is_waiting(one) THEN RAISE EXCEPTION 'only a person proves an address' USING ERRCODE = '22023'; END IF;
  IF folded IS NULL THEN RETURN one; END IF;                                        -- nothing could wait at such a one
  PERFORM public.core_hold_pass(hash);
  other := public.core_who_has(hash);
  IF other <> one AND EXISTS (SELECT 1 FROM public.pass p WHERE p.account = other AND public.core_address(p.said->'way'->>'address') = folded) THEN
    RAISE EXCEPTION 'this address is somebody else''s' USING ERRCODE = '23505'; END IF;
  -- The invitations that waited go to this person, each in the name of whoever said it. There is nothing else to hand over: an
  -- Account that waits has no Right anywhere, and so made nothing
  IF public.core_is_waiting(other) THEN
    INSERT INTO public.fact (node, body, source, by) SELECT one, f.body || '{"moved": true}', 'consent', f.by FROM public.core_yeses(other, "to" => one) y JOIN public.fact f ON f.node = other AND f.id = y.id
      WHERE y.by_group ORDER BY f.id;
    PERFORM public.core_account_over(other, 'came');
  END IF;
  INSERT INTO public.pass AS p (key, account, until, said) VALUES (hash, one, 'infinity', jsonb_build_object('address', folded))
  ON CONFLICT ON CONSTRAINT pass_pkey DO UPDATE SET account = excluded.account, until = excluded.until, said = excluded.said WHERE p.account IS DISTINCT FROM excluded.account;
  RETURN one;
END$$;

-- * The first Keeper of the Brain: whoever proves the address it was made for, while nobody keeps it. Only the id of the Account that waits for this address is
-- kept (create/first-account.sql). True: this call did it.
CREATE FUNCTION core_first_keeper(account uuid, address text) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE hash constant text := public.core_address_key(address); by_itself boolean;
BEGIN
  PERFORM public.core_must_be('signin');
  PERFORM public.core_hold_pass(hash);                                              -- two sign-ins at once: the second finds that somebody keeps it
  IF NOT (public.core_is_person(account) AND public.core_brain_waits_for(public.core_who_has(hash))) THEN RETURN false; END IF;
  by_itself := public.core_begin_by_itself();
  INSERT INTO public.link (src, dst, kind) VALUES (account, public.core_all_group(), public.core_link_of(public.core_right_of('keep'))) ON CONFLICT (src, kind, dst) DO UPDATE SET until = NULL;
  PERFORM public.core_end_by_itself(by_itself);
  RETURN true;
END$$;
