#!/usr/bin/env python3
"""shared/checks/gates/schema.py DSN · the canonical digest of a database's schema AND behaviour, as JSON on stdout, read from pg_catalog only:
  tables     every table and view outside the system schemas: each column's type, NOT NULL, default and column grants, plus the
             table's owner, grants, and whether row-level security is enabled and forced
  functions  every function: argument types, result, language, SECURITY DEFINER, volatility, settings, owner, grants, and the sha256
             of its body (so a rewritten core_may_see is a change)
  triggers   every trigger (pg_get_triggerdef, and whether it is enabled); internal ones are the constraints below
  policies   every row-level security policy: command, permissive, roles, USING and WITH CHECK
  constraints, indexes   pg_get_constraintdef, pg_get_indexdef
  sequences, types, schemas, roles, default_acl   owners, grants, role attributes and memberships (not the bootstrap superuser)
A partition says what it is part of and its bounds, "(partition)"; clock is the database's own UTC date when the digest was made, so
shared/checks/gates/seal reads the change stream's day tables (change_YYYYMMDD, made for today and the two days after) by their distance
from it. postgres_major is the server's major version: grants and catalogs differ between majors (PostgreSQL 17 gives a table's owner
MAINTAIN, "m"), so shared/checks/gates/seal records and checks the seal on one pinned major only and refuses a digest of any other.
Objects that belong to an extension are left out. Sorted, so only a real change moves the bytes. shared/deploy/proofs/imagecheck.sh runs it on the
fresh install it makes (migrate with FIRST_OPERATOR_EMAIL) and `shared/checks/gates/seal check-schema` compares it with schema.seal.json; `seal schema
<file>` freezes a reviewed change. Read-only."""
import hashlib, json, sys
import psycopg

SYS = "('pg_catalog', 'information_schema', 'pg_toast')"
NS = lambda col: "%s NOT IN %s AND %s NOT LIKE 'pg_temp%%' AND %s NOT LIKE 'pg_toast_temp%%'" % (col, SYS, col, col)
NOEXT = "NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = %s AND d.deptype = 'e')"
acl = lambda a: " ".join(sorted(a)) if a else "-"

with psycopg.connect(sys.argv[1]) as c:
    c.execute("SET TRANSACTION READ ONLY")
    q = lambda sql, *a: c.execute(sql, a or None).fetchall()
    out = {k: {} for k in ("tables", "functions", "triggers", "policies", "constraints", "indexes", "sequences", "types", "schemas", "roles", "default_acl")}
    for ns, name, kind, oid, owner, racl, rls, force, part in q(
            "SELECT n.nspname, k.relname, k.relkind, k.oid, pg_get_userbyid(k.relowner), k.relacl::text[], k.relrowsecurity, k.relforcerowsecurity, "
            "CASE WHEN k.relispartition THEN (SELECT 'of ' || pn.nspname || '.' || pc.relname || ' ' || pg_get_expr(k.relpartbound, k.oid) "
            "FROM pg_inherits i JOIN pg_class pc ON pc.oid = i.inhparent JOIN pg_namespace pn ON pn.oid = pc.relnamespace WHERE i.inhrelid = k.oid) END "
            "FROM pg_class k JOIN pg_namespace n ON n.oid = k.relnamespace WHERE k.relkind IN ('r', 'p', 'v', 'm') AND " + NS("n.nspname")
            + " AND " + NOEXT % "k.oid"):
        cols = {}
        for col, typ, nn, dflt, cacl in q(
                "SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, pg_get_expr(d.adbin, d.adrelid), a.attacl::text[] "
                "FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
                "WHERE a.attrelid = %s AND a.attnum > 0 AND NOT a.attisdropped", oid):
            cols[col] = typ + (" NOT NULL" if nn else "") + (" DEFAULT " + dflt if dflt else "") + (" GRANT " + acl(cacl) if cacl else "")
        cols["(table)"] = "%s owner %s grants %s rls %s%s" % ({"v": "view", "m": "matview"}.get(kind, "table"), owner, acl(racl),
                                                            "on" if rls else "off", " forced" if force else "")
        if part: cols["(partition)"] = part
        if kind in ("v", "m"): cols["(definition)"] = hashlib.sha256(c.execute("SELECT pg_get_viewdef(%s)", (oid,)).fetchone()[0].encode()).hexdigest()
        out["tables"]["%s.%s" % (ns, name)] = dict(sorted(cols.items()))
    for ns, name, args, res, lang, secdef, vol, cfg, owner, pacl, src in q(
            "SELECT n.nspname, p.proname, pg_get_function_identity_arguments(p.oid), pg_get_function_result(p.oid), l.lanname, p.prosecdef, "
            "p.provolatile, p.proconfig, pg_get_userbyid(p.proowner), p.proacl::text[], p.prosrc FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
            "JOIN pg_language l ON l.oid = p.prolang WHERE " + NS("n.nspname") + " AND " + NOEXT % "p.oid"):
        out["functions"]["%s.%s(%s)" % (ns, name, args)] = "returns %s | %s | %s | %s | set %s | owner %s | grants %s | body %s" % (
            res or "-", lang, "security definer" if secdef else "invoker", {"i": "immutable", "s": "stable", "v": "volatile"}[vol],
            acl(cfg), owner, acl(pacl), hashlib.sha256((src or "").encode()).hexdigest())
    for ns, rel, name, d, en in q(
            "SELECT n.nspname, k.relname, t.tgname, pg_get_triggerdef(t.oid), t.tgenabled FROM pg_trigger t JOIN pg_class k ON k.oid = t.tgrelid "
            "JOIN pg_namespace n ON n.oid = k.relnamespace WHERE NOT t.tgisinternal AND " + NS("n.nspname")):
        out["triggers"]["%s.%s.%s" % (ns, rel, name)] = "%s | enabled %s" % (d, en)
    for ns, rel, name, cmd, perm, roles, qual, chk in q(
            "SELECT schemaname, tablename, policyname, cmd, permissive, roles::text[], qual, with_check FROM pg_policies WHERE " + NS("schemaname")):
        out["policies"]["%s.%s.%s" % (ns, rel, name)] = "%s %s to %s | using %s | check %s" % (cmd, perm, acl(roles), qual or "-", chk or "-")
    for ns, rel, name, d in q(
            "SELECT n.nspname, k.relname, o.conname, pg_get_constraintdef(o.oid) FROM pg_constraint o JOIN pg_class k ON k.oid = o.conrelid "
            "JOIN pg_namespace n ON n.oid = k.relnamespace WHERE " + NS("n.nspname")):
        out["constraints"]["%s.%s.%s" % (ns, rel, name)] = d
    for ns, name, d in q(
            "SELECT schemaname, indexname, indexdef FROM pg_indexes WHERE " + NS("schemaname")):
        out["indexes"]["%s.%s" % (ns, name)] = d
    for ns, name, owner, sacl in q(
            "SELECT n.nspname, k.relname, pg_get_userbyid(k.relowner), k.relacl::text[] FROM pg_class k JOIN pg_namespace n ON n.oid = k.relnamespace "
            "WHERE k.relkind = 'S' AND " + NS("n.nspname")):
        out["sequences"]["%s.%s" % (ns, name)] = "owner %s grants %s" % (owner, acl(sacl))
    for ns, name, typ in q(
            "SELECT n.nspname, t.typname, t.typtype FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace "
            "WHERE t.typtype IN ('e', 'd', 'c') AND (t.typtype <> 'c' OR (SELECT k.relkind FROM pg_class k WHERE k.oid = t.typrelid) = 'c') AND " + NS("n.nspname")):
        out["types"]["%s.%s" % (ns, name)] = typ
    for name, owner, nacl in q(
            "SELECT nspname, pg_get_userbyid(nspowner), nspacl::text[] FROM pg_namespace WHERE " + NS("nspname") + " AND nspname <> 'pg_toast'"):
        out["schemas"][name] = "owner %s grants %s" % (owner, acl(nacl))
    for name, su, inh, cr, cdb, login, bypass, lim, members in q(
            "SELECT r.rolname, r.rolsuper, r.rolinherit, r.rolcreaterole, r.rolcreatedb, r.rolcanlogin, r.rolbypassrls, r.rolconnlimit, "
            "ARRAY(SELECT g.rolname || CASE WHEN m.admin_option THEN ' (admin)' ELSE '' END FROM pg_auth_members m JOIN pg_roles g ON g.oid = m.roleid "
            "WHERE m.member = r.oid ORDER BY 1) FROM pg_roles r WHERE r.rolname NOT LIKE 'pg\\_%%' AND r.oid <> 10"):
        out["roles"][name] = "super %s inherit %s createrole %s createdb %s login %s bypassrls %s connlimit %s member of %s" % (
            su, inh, cr, cdb, login, bypass, lim, acl(members))
    for role, ns, kind, dacl in q(
            "SELECT pg_get_userbyid(d.defaclrole), coalesce(n.nspname, '*'), d.defaclobjtype, d.defaclacl::text[] FROM pg_default_acl d "
            "LEFT JOIN pg_namespace n ON n.oid = d.defaclnamespace"):
        out["default_acl"]["%s %s %s" % (role, ns, kind)] = acl(dacl)
    major = int(c.execute("SHOW server_version_num").fetchone()[0]) // 10000
    clock = c.execute("SELECT ((now() AT TIME ZONE 'UTC')::date)::text").fetchone()[0]
print(json.dumps(dict({k: dict(sorted(v.items())) for k, v in out.items()}, postgres_major=major, clock=clock), indent=1, sort_keys=True))
