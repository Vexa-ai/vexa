"""Statements shaped like a gated read and a gated list. The access check is never in a statement's own text: it is a call to an
owner-rights function (core/sql/access/who-sees.sql), and the caller comes from the transaction setting. Tests in access/ and speed/
take them from here, so the access tests and the speed tests measure the same text."""
# read one node with its 50 newest facts, its plain links to nodes the caller may see, and whether the caller may change it
READ = """
SELECT v.id, v.body, v.rev, v.by,
  (SELECT coalesce(json_agg(f), '[]') FROM (SELECT id, body FROM fact WHERE node = v.id ORDER BY id DESC LIMIT 50) f) AS facts,
  (SELECT coalesce(json_agg(x), '[]') FROM (
      SELECT l.dst AS id, l.kind, 'out' AS dir FROM link l WHERE l.src = v.id AND l.kind >= 100 AND core_may_see(l.dst)
      UNION ALL
      SELECT l.src, l.kind, 'in' FROM link l WHERE l.dst = v.id AND l.kind >= 100 AND core_may_see(l.src)) x) AS links,
  core_may_change(v.id) AS can_change
FROM node v WHERE v.id = %(n)s AND core_may_see(v.id)"""
# the caller's own space, newest first; c = the cursor (the last id of the previous page, or NULL)
LIST = "SELECT n.id, left(n.body, 60) FROM node n WHERE n.id IN (SELECT core_list(%(c)s, %(lim)s)) ORDER BY n.id DESC"
SEE = "SELECT id FROM node WHERE id = %s AND core_may_see(id)"
EDIT = "UPDATE node SET body = 'changed by ' || current_setting('core.caller'), rev = rev + 1 WHERE id = %s AND core_may_change(id)"
