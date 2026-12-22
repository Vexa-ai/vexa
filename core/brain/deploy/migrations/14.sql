-- deploy/migrations/14.sql · step 13 -> 14 (core/sql/24-consent-join.sql): joining gives members and the admin no rights over the person (schema step 14; defect A of the
-- an independent run, 21 Nov 2026: the documented join recipe had the person grant the group change on their own node, so every
-- co-member and the admin could then edit, erase or re-link the person).
-- The person writes, on their own node, a fact with source "consent":
--   {"consent": "member", "group": "<group id>", "until": "<timestamp>"}   ("until" required, at most 7 days after the fact)
-- A holder of change on that group may then add the member link (person -> group) once, before "until"; the insert writes
-- {"consent_used": "<fact id>", "group": ...} beside it, so a consent is used once. Only the person can write it (fact.by is the
-- caller and cannot be set). Leaving is unchanged: the person ends their own member link.
-- from_sql: d8e48703aded26ef
-- compat_min: 1
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION link_rights() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    ok := CASE WHEN adding THEN public.core_may_change(r.src) AND public.core_may_change(r.dst)
               ELSE r.src = me OR public.core_may_change(r.src) OR public.core_may_change(r.dst) END;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF NOT ok AND TG_OP = 'INSERT' AND r.kind = 1 AND public.core_may_change(r.dst) THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent, one join (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent');
        ok := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- Open question: any holder of `change` may end another holder's `change`, the creator's included.
      -- Current rule: allowed (except the node's last lasting one, rule 3). The creator has no standing above other editors.
      -- If the answer differs, this line is the one spot that changes.
      ok := r.src = me OR public.core_may_change(r.dst);
    END IF;
  ELSE
    ok := public.core_may_change(r.src);
  END IF;
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$$;

-- the door: the walls admit a member link only with change on both ends, so a consent join goes through core_member_add, which
-- inserts exactly one member link as core_owner; rule 7 (link_rights above) still decides, with the caller the API set.
CREATE FUNCTION core_member_add(person uuid, grp uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_caller();
  INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
END$$;
REVOKE EXECUTE ON FUNCTION core_member_add(uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_member_add(uuid, uuid) TO core_app;
