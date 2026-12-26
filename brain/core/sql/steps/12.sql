-- deploy/migrations/12.sql · step 11 -> 12: only you can create your own id; every other node id is minted by the core or derived
-- from the caller and the caller's key (core/sql/23-own-ids.sql, whole). core_app loses INSERT on node.id. Older code that names
-- ids breaks on purpose: it is not compatible (compat_min 12).
-- Cost on the most common write (one POST /v1/node, 900 per cell, PostgreSQL 16 2 CPU / 2 GB, load 20-28, spikes/step12-cost):
-- durable (production's path): minted 0.973x, keyed 0.927x of step 11 (inside the flush noise); not durable: minted 1.102x, keyed
-- 1.114x (a hair over the 1.10 line). Likely cause: brain-api asks for core_caller() on every create; follow-up after the rollout
-- path is clear: skip that round trip when no `id` is given, and re-measure.
-- from_sql: df08f377d4cd62eb
-- compat_min: 12
SET ROLE core_owner;

REVOKE INSERT (id) ON node FROM core_app;
GRANT INSERT (body) ON node TO core_app;

CREATE FUNCTION core_key_id(key text) RETURNS uuid LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE h bytea;
BEGIN
  IF key IS NULL OR length(key) = 0 OR length(key) > 200 THEN RAISE EXCEPTION 'a key is 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  h := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:' || public.core_caller()::text || ':' || key, 'UTF8')) from 1 for 16);
  h := set_byte(h, 6, (get_byte(h, 6) & 15) | 128);     -- version 8
  h := set_byte(h, 8, (get_byte(h, 8) & 63) | 128);     -- variant 10
  RETURN encode(h, 'hex')::uuid;
END$$;

CREATE FUNCTION core_node_self(body text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  INSERT INTO public.node (id, body) VALUES (me, body);
  RETURN me;
END$$;

-- a minted id the caller can learn: a plain INSERT with RETURNING cannot read back a node that has no change link yet (the walls)
CREATE FUNCTION core_node_new(body text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid := public.core_new_id();
BEGIN
  PERFORM public.core_caller();
  INSERT INTO public.node (id, body) VALUES (n, body);
  RETURN n;
END$$;

-- -> (id, created): created false when the caller's node at this key already exists (nothing written)
CREATE FUNCTION core_node_key(key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE k uuid := public.core_key_id(key); r uuid;
BEGIN
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

REVOKE EXECUTE ON FUNCTION core_key_id(text), core_node_self(text), core_node_new(text), core_node_key(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_key_id(text), core_node_self(text), core_node_new(text), core_node_key(text, text) TO core_app;
