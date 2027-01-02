-- What an Account is, by which Grant somebody asks, and for whom; and which Facts of a Node are read. Who sees and changes what, rules.sql says alone (core_sees, core_access).
--
-- A Node that is not there and one the caller may not see are answered alike.
SET ROLE core_owner;

-- ---- What an Account is

-- * The Kinds of an Account, and those of a person among them. Said here alone. In SQL and with no SET: so PostgreSQL puts the words into the question that asks, and finds them by the index.
CREATE FUNCTION core_kind_of_account(kind text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$ SELECT $1 IN ('User', 'Program', 'Identity', 'Account') $$;
CREATE FUNCTION core_kind_of_person(kind text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$ SELECT $1 = 'User' $$;

-- * An Account is known by its Kind, one that has ended too: a person, an agent, as whom the Automations of a Package act, or the Brain itself.
CREATE FUNCTION core_is_account(node uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.node n WHERE n.id = $1 AND public.core_kind_of_account(n.kind)); END$$;

-- * A person who can act: an Account that lives and that people sign in to, or will. No Group, no program, no Account of the Brain.
CREATE FUNCTION core_is_person(account uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.node n WHERE n.id = $1 AND public.core_kind_of_person(n.kind) AND n.ended IS NULL); END$$;

-- * The Account of a person, also when it has ended: not of the Brain, a Group or a program.
CREATE FUNCTION core_is_persons_account(account uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node n WHERE n.id = $1 AND public.core_kind_of_person(n.kind)) $$;

-- * The closed Group that somebody has for themselves. What they make stands there, unless they name another. NULL: they have none.
CREATE FUNCTION core_group_of_their_own(person uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN CASE WHEN $1 IS NOT NULL THEN public.core_node_at('account-group:' || $1, $1) END; END$$;

-- * Who has this Group for themselves. NULL: nobody, it is one of several people.
CREATE FUNCTION core_whose_group("group" uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT g.owner FROM public.node g WHERE g.id = $1 AND g.id = public.core_group_of_their_own(g.owner) $$;

-- * The two Groups inside the Group somebody has for themselves, where their own Connections lie which the Broker may read: for good, or only while a key is tried (grants.sql).
CREATE FUNCTION core_groups_for_broker(person uuid) RETURNS TABLE (for_good uuid, tried uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_node_at('connected-group:' || $1, $1), public.core_node_at('tried-group:' || $1, $1) $$;

-- * Was this person erased. Their Node stays, empty, with this one Fact.
CREATE FUNCTION core_erased(account uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = $1 AND f.source = 'core' AND f.body->>'op' = 'erase.done') $$;

-- ---- The Grant somebody asks by
-- A Grant is a Node its person wrote by their own hand: who may act for them, at which Connection, until when. One that is over never lives again: a new yes is a new one.

-- Did its person or the Broker say that it is over.
CREATE FUNCTION core_said_over("grant" uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.fact f WHERE f.node = $1 AND f.body->>'kind' = 'grant' AND f.body->>'state' IN ('revoked', 'expired')); END$$;

-- * Until when it was given. NULL when it is none, or says no time: then it does not live either.
CREATE FUNCTION core_grant_end("grant" uuid) RETURNS timestamptz LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN (
    SELECT CASE WHEN pg_input_is_valid(said.expires, 'timestamptz') THEN said.expires::timestamptz END
      FROM (SELECT public.core_json(g.body)->>'expires' AS expires FROM public.node g WHERE g.id = $1 AND g.kind = 'Grant') said);
END$$;

-- Is it a Grant that is not over: written by the person it speaks of, whose it still is; it has not ended, its time is not past, and nobody said that it is over.
CREATE FUNCTION core_grant_stands("grant" uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN coalesce((SELECT public.core_json(g.body)->>'person' = g.owner::text AND g.by = g.owner AND public.core_grant_end(g.id) > now() AND NOT public.core_said_over(g.id)
                     FROM public.node g WHERE g.id = $1 AND g.kind = 'Grant' AND g.ended IS NULL), false);
END$$;

-- * Does it live: it stands, and its person can act. Asked in every statement that goes by a Grant. NULL: no.
CREATE FUNCTION core_grant_lives("grant" uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN public.core_grant_stands($1) AND public.core_is_person((SELECT g.owner FROM public.node g WHERE g.id = $1)); END$$;

-- ---- Who is asking

-- * Has this session its job now, by the clock: a write may have waited long. Before it took one, and after it gave it back, whoever comes by the key of a job only looks.
-- Decides nothing: it reads the clock of a session.
CREATE FUNCTION core_job_is_taken(session uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.session s WHERE s.id = $1 AND s.job IS NOT NULL AND s.job_until > clock_timestamp()); END$$;

-- ---- What they see

-- * Does the caller see this one Node, and may they change it: as core_sees and core_access say of many.
CREATE FUNCTION core_may_see(node uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.core_sees(ARRAY[$1])); END$$;
CREATE FUNCTION core_may_change(node uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN EXISTS (SELECT 1 FROM public.core_access(ARRAY[$1]) a WHERE a.may_change); END$$;
