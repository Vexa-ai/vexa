-- One line that identifies a loaded data set on the promoted schema (uuid ids, closure with a kind column).
-- Row counts per table and a hash of a sorted sample: every M-th row by a hash of its id (psql -v M=1 takes every row).
-- Left out on purpose, because they differ from run to run: every `at`, and the value of every end time (only whether one is set),
-- and the numbers of facts and links: several sessions load at once.
SELECT 'node=' || (SELECT count(*) FROM node)
    || ',link=' || (SELECT count(*) FROM link)
    || ',fact=' || (SELECT count(*) FROM fact)
    || ',closure=' || (SELECT count(*) FROM closure)
    || ',sample=' || md5(
         (SELECT coalesce(string_agg(id::text || ':' || rev || ':' || by::text || ':' || body, '|' ORDER BY id), '') FROM node WHERE abs(hashtext(id::text)) % :M = 0)
      || (SELECT coalesce(string_agg(src::text || '>' || dst::text || '/' || kind || '/' || by::text || '/' || (until IS NOT NULL)::text, '|' ORDER BY src, kind, dst), '') FROM link WHERE abs(hashtext(src::text)) % :M = 0)
      || (SELECT coalesce(string_agg(node::text || '=' || source || ':' || by::text || ':' || (body - 'until' - 'lid')::text, '|' ORDER BY node, source, by, (body - 'until' - 'lid')::text), '') FROM fact WHERE abs(hashtext(node::text)) % :M = 0)
      || (SELECT coalesce(string_agg(node::text || '^' || kind || '^' || anc::text || '^' || paths, '|' ORDER BY node, kind, anc), '') FROM closure WHERE abs(hashtext(node::text)) % :M = 0));
