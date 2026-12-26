-- One line that identifies a loaded data set: row counts per table and a hash of a small sorted sample.
-- Works on the clean layout (node, link, fact, closure). Used by stand/fixture.sh after every load.
SELECT 'node=' || (SELECT count(*) FROM node)
    || ',link=' || (SELECT count(*) FROM link)
    || ',fact=' || (SELECT count(*) FROM fact)
    || ',closure=' || (SELECT count(*) FROM closure)
    || ',sample=' || md5(
         (SELECT coalesce(string_agg(id::text || ':' || body, '|' ORDER BY id), '') FROM node WHERE abs(hashtext(id::text)) % 997 = 0)
      || (SELECT coalesce(string_agg(src::text || '>' || dst::text || '/' || kind::text, '|' ORDER BY src, kind, dst), '') FROM link WHERE abs(hashtext(src::text)) % 997 = 0)
      || (SELECT coalesce(string_agg(node::text || '=' || body::text, '|' ORDER BY node, id), '') FROM fact WHERE abs(hashtext(node::text)) % 997 = 0)
      || (SELECT coalesce(string_agg(node::text || '^' || anc::text, '|' ORDER BY node, anc), '') FROM closure WHERE abs(hashtext(node::text)) % 97 = 0));
