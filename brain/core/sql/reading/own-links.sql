-- The links of a Node that lie under the keys of who asks, and no others. A search along links, a walk and the page of a Node all begin here.
--
-- «United States» stands in the Brain once, and hundreds of Groups that know nothing of each other tie their people to it. Whoever began there and went outward would go
-- through the links of them all: they would wait for what strangers wrote, be refused for its number, and learn that number by both. So:
--   out of a Node   its own links are read. Only whoever may change a Node ties it to something, so no stranger adds to them
--   into a Node     everybody who sees it may tie theirs to it. When few links lead into it (links_into_look_most), or when all who see it are known to the caller
--                   and there are not more links than the caller has Nodes, the links into it are read. Else one goes through what is the caller's own, and looks of each
--                   whether it is tied to that Node
-- Both sides find the same links. What is counted is only what lies under the keys, so no number, no refusal and no short page tells of anything else.
-- By the time it takes, somebody patient who ties and unties links of their own and asks again and again may find how many links strangers have there, up to those few: no name
-- and no content, and of more it tells nothing. That people of one's own Groups tied more to a Node than one sees may still be read from it.
-- The keys: find.sql. Whether a Node is seen now is asked of core_access by whoever calls this.
SET ROLE core_owner;

-- The links of one kind between these Nodes and what lies under the keys: `node` is one of these, `other` the far end. outward: those that go out from these.
-- through: whether to go through what is the caller's own; NULL: it is found out here. Those of a Right are never gone along.
-- One plan for all (force_generic_plan): each way is by an index, however many Nodes are asked about, and with thousands to plan anew takes longer than to read them.
-- Each LATERAL with an OFFSET 0 is one look into the index for each link, or for each own Node. Without it PostgreSQL may begin at the far end: with all that is the caller's own, or with
-- the links of everybody.
CREATE FUNCTION core_own_links(nodes uuid[], kind smallint, outward boolean, keys uuid[], through boolean DEFAULT NULL) RETURNS TABLE (node uuid, other uuid) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_variable
BEGIN
  IF kind < 100 THEN RETURN; END IF;
  IF outward THEN
    RETURN QUERY SELECT l.src, l.dst FROM public.link l CROSS JOIN LATERAL (SELECT 1 FROM public.node n WHERE n.id = l.dst AND n.holders && keys OFFSET 0) his WHERE l.src = ANY (nodes) AND l.kind = kind;
  ELSIF NOT coalesce(through, EXISTS (SELECT 1 FROM public.core_from_own(nodes, keys))) THEN
    RETURN QUERY SELECT l.dst, l.src FROM public.link l CROSS JOIN LATERAL (SELECT 1 FROM public.node n WHERE n.id = l.src AND n.holders && keys OFFSET 0) his WHERE l.dst = ANY (nodes) AND l.kind = kind;
  ELSE
    RETURN QUERY SELECT l.dst, l.src FROM public.core_own(keys) s(id) CROSS JOIN LATERAL (SELECT k.src, k.dst FROM public.link k WHERE k.src = s.id AND k.kind = kind OFFSET 0) l
                  WHERE l.dst IN (SELECT unnest(nodes));
  END IF;
END$$;

-- One hop back along a link: who is tied to these Nodes, for a question that goes many hops. Where it goes through the caller's own, all links of this kind that go out from there are
-- kept, `ones[i]` to `ends[i]` by the kind `kept`, and the next hop by the same kind only looks among them. So one's own is gone through once, however many hops there are.
CREATE FUNCTION core_hop_back(nodes uuid[], kind smallint, keys uuid[], INOUT kept smallint, INOUT ones uuid[], INOUT ends uuid[], OUT tied uuid[]) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
BEGIN
  IF kept IS DISTINCT FROM kind THEN
    IF NOT EXISTS (SELECT 1 FROM public.core_from_own(nodes, keys)) THEN
      tied := ARRAY(SELECT l.other FROM public.core_own_links(nodes, kind, false, keys, false) l); RETURN; END IF;
    kept := kind;
    SELECT o.ones, o.ends INTO ones, ends FROM public.core_own_out(kind, keys) o;
  END IF;
  tied := ARRAY(SELECT t.one FROM unnest(ones, ends) t(one, at_end) WHERE t.at_end IN (SELECT unnest(nodes)));
END$$;

-- All links of a kind that go out from what is the caller's own. Each is one look into the index from there; the links of all others are never read through.
CREATE FUNCTION core_own_out(kind smallint, keys uuid[], OUT ones uuid[], OUT ends uuid[]) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off
SET enable_hashjoin = off SET enable_mergejoin = off SET enable_seqscan = off AS $$
#variable_conflict use_variable
BEGIN
  SELECT coalesce(array_agg(l.src), '{}'), coalesce(array_agg(l.dst), '{}') INTO ones, ends FROM public.core_own(keys) m(id) JOIN public.link l ON l.src = m.id AND l.kind = kind;
END$$;

-- The same for pages of links: what is tied to these Nodes by one kind of link, or by all that Packages named. besides: who is looked at too, though they lie
-- under no key.
CREATE FUNCTION core_own_into(nodes uuid[], only_kind smallint, keys uuid[], besides uuid[], with_ended boolean, OUT into_nodes uuid[], OUT kinds smallint[], OUT ids uuid[])
LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_custom_plan AS $$
#variable_conflict use_variable
BEGIN
  WITH own AS MATERIALIZED (SELECT m.id FROM public.core_own(keys) m(id) UNION SELECT unnest(besides)),
       tied AS (SELECT l.dst, l.kind, own.id FROM own CROSS JOIN LATERAL (SELECT k.kind, k.dst, k.until FROM public.link k
                         WHERE k.src = own.id AND CASE WHEN only_kind IS NULL THEN k.kind >= 100 ELSE k.kind = only_kind END OFFSET 0) l
                 WHERE l.dst IN (SELECT unnest(nodes)) AND (with_ended OR l.until IS NULL OR l.until > now()))
  SELECT array_agg(t.dst), array_agg(t.kind), array_agg(t.id) INTO into_nodes, kinds, ids FROM tied t;
END$$;

-- * Those of these Nodes for whose links one goes through what is the caller's own: none when few lead into all of them together. Else where a stranger sees it, and where
-- more lead into it than are looked at for one page and than the caller has Nodes. So whoever once saw it, before they left a Group or their Right was taken back, cannot make it slow for ever by what they tied then.
CREATE FUNCTION core_from_own(nodes uuid[], keys uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE few bigint := public.core_number('links_into_look_most')::int; many bigint; strange uuid[]; mine bigint; full_of uuid[];
BEGIN
  IF NOT EXISTS (SELECT 1 FROM unnest(nodes) u(id) CROSS JOIN LATERAL (SELECT 1 FROM public.link l WHERE l.dst = u.id AND l.kind >= 100 LIMIT few + 1) l OFFSET few) THEN RETURN; END IF;
  many := public.core_number('links_look_most')::int;
  strange := ARRAY(SELECT public.core_with_strangers(nodes, keys));
  RETURN QUERY SELECT unnest(strange);
  full_of := ARRAY(SELECT u.id FROM unnest(nodes) u(id) WHERE u.id <> ALL (strange) AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = u.id AND l.kind >= 100 OFFSET many));
  IF full_of = '{}' THEN RETURN; END IF;
  mine := (SELECT count(*) FROM public.core_own(keys));
  IF mine <= many THEN RETURN QUERY SELECT unnest(full_of); RETURN; END IF;
  RETURN QUERY SELECT u.id FROM unnest(full_of) u(id) WHERE EXISTS (SELECT 1 FROM public.link l WHERE l.dst = u.id AND l.kind >= 100 OFFSET mine);
END$$;

-- ---- What only this file uses

-- All that lies under the keys, by the index of the search alone, as in core_candidates (find.sql).
CREATE FUNCTION core_own(keys uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE ROWS 10000 SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_custom_plan
SET enable_seqscan = off SET enable_indexscan = off SET enable_indexonlyscan = off SET enable_tidscan = off AS $$
BEGIN RETURN QUERY SELECT n.id FROM public.node n WHERE n.holders <> '{}' AND n.holders && $1; END$$;
