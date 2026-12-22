-- core/sql/32-public.sql · schema step 21 (numbered 20 until the worker lands): who may make a node readable by everyone (publish design,
-- 24 Nov 2026 18:36Z, R5). Before this step any holder of change on a node could grant "all" see or change on it (rule 7, kinds
-- 2 and 3 need change on the target only). Now a grant FROM "all" (see or change, added or lengthened) is accepted only from the
-- operator, a member of the operator group (any depth), or a holder of change on that group. Ending such a grant (unpublishing)
-- keeps rule 7. Putting a node `in` a collection "all" may see (any depth) makes it readable by everyone as well, so that is held to
-- the same rule (found in review). Generic access, no product words: the group is the one bootstrap creates (operator:group, keyed by the operator).
SET ROLE core_owner;

CREATE FUNCTION core_public_grantor(me uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); g uuid; h bytea;
BEGIN
  IF me IS NULL OR op IS NULL THEN RETURN false; END IF;
  IF me = op THEN RETURN true; END IF;
  h := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:' || op::text || ':operator:group', 'UTF8')) from 1 for 16);
  h := set_byte(h, 6, (get_byte(h, 6) & 15) | 128);     -- the same id core_key_id('operator:group') gives the operator (23-own-ids)
  h := set_byte(h, 8, (get_byte(h, 8) & 63) | 128);
  g := encode(h, 'hex')::uuid;
  RETURN EXISTS (SELECT 1 FROM public.closure c WHERE c.node = me AND c.anc = g AND c.kind = 1)
      OR EXISTS (SELECT 1 FROM public.link l WHERE l.src = me AND l.dst = g AND l.kind = 3 AND (l.until IS NULL OR l.until > now()));
END$$;

-- named before link_rights, so it fires first (row triggers fire in name order); it only refuses, never allows.
-- Two ways make a node readable by everyone, and both are held to the same rule (05-access: a grant on a collection reaches what
-- is in it, any depth): a grant from "all" on the node, and filing the node `in` a collection that "all" may already see.
CREATE FUNCTION link_public() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE adds boolean := TG_OP = 'INSERT' OR (NEW.until IS DISTINCT FROM OLD.until
                                             AND NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until)));
BEGIN
  IF NOT adds THEN RETURN NEW; END IF;          -- ending or shortening a link keeps rule 7 (unpublishing)
  IF NEW.src = '00000000-0000-0000-0000-000000000001' AND NEW.kind IN (2, 3)
     AND NOT (TG_OP = 'INSERT' AND NEW.kind = 3 AND NEW.src = public.core_caller()
              AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = NEW.dst AND kind = 3))   -- a new node's first change link (rule 7's own exemption)
     AND NOT public.core_public_grantor(public.core_caller()) THEN
    RAISE EXCEPTION 'caller % may not make node % readable by everyone (only the operator group publishes)', public.core_caller(), NEW.dst
      USING ERRCODE = '42501';
  END IF;
  IF NEW.kind = 5 AND NEW.dst <> '00000000-0000-0000-0000-000000000001'   -- `in` "all" itself: refused by rule 2 (implicit)
     AND EXISTS (SELECT 1 FROM public.link a
                 WHERE a.dst = ANY (ARRAY[NEW.dst] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = NEW.dst AND c.kind = 5))
                   AND a.kind BETWEEN 2 AND 3 AND a.src = '00000000-0000-0000-0000-000000000001'
                   AND (a.until IS NULL OR a.until > now()))
     AND NOT public.core_public_grantor(public.core_caller()) THEN
    RAISE EXCEPTION 'caller % may not put node % in %, which everyone may see: that makes it readable by everyone (only the operator group publishes)',
      public.core_caller(), NEW.src, NEW.dst USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER link_public BEFORE INSERT OR UPDATE ON link FOR EACH ROW EXECUTE FUNCTION link_public();
REVOKE EXECUTE ON FUNCTION core_public_grantor(uuid) FROM PUBLIC;
