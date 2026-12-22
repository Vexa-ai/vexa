-- core-people's checksum (same fields), plus the two derived tables the promoted core keeps: counts of search_idx and cgrant and a hash
-- of every M-th search_idx row by a hash of its node. Times and end-time values are left out.
SELECT 'node=' || (SELECT count(*) FROM node)
    || ',link=' || (SELECT count(*) FROM link)
    || ',fact=' || (SELECT count(*) FROM fact)
    || ',closure=' || (SELECT count(*) FROM closure)
    || ',sample=' || md5(
         (SELECT coalesce(string_agg(id::text || ':' || rev || ':' || by::text || ':' || body, '|' ORDER BY id), '') FROM node WHERE abs(hashtext(id::text)) % :M = 0)
      || (SELECT coalesce(string_agg(src::text || '>' || dst::text || '/' || kind || '/' || by::text || '/' || (until IS NOT NULL)::text, '|' ORDER BY src, kind, dst), '') FROM link WHERE abs(hashtext(src::text)) % :M = 0)
      || (SELECT coalesce(string_agg(node::text || '#' || id || '=' || source || ':' || by::text || ':' || (body - 'until')::text, '|' ORDER BY node, id), '') FROM fact WHERE abs(hashtext(node::text)) % :M = 0)
      || (SELECT coalesce(string_agg(node::text || '^' || kind || '^' || anc::text || '^' || paths, '|' ORDER BY node, kind, anc), '') FROM closure WHERE abs(hashtext(node::text)) % :M = 0))
    || ',search_idx=' || (SELECT count(*) FROM search_idx)
    || ',cgrant=' || (SELECT count(*) FROM cgrant)
    || ',search_sample=' || md5((SELECT coalesce(string_agg(key::text || '/' || term || '/' || node::text, '|' ORDER BY key, term, node), '') FROM search_idx WHERE abs(hashtext(node::text)) % :M = 0));
