"""What each route answers."""

import json
import psycopg
import time

from core.api.connections import calls as connections_calls
from core.api.connections import own_keys
from core.api.mcp import endpoint
from core.api.records import batch
from core.api.records import budget
from core.api.records import bytes as records_bytes
from core.api.records import find
from core.api.records import keys
from core.api.records import life
from core.api.records import nodes
from core.api.records import releases
from core.api.records import requests
from core.api.records import search
from core.api.records import settings
from core.api.records import signed
from core.api.records import tally
from core.api.records import used
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.runs import claim
from core.api.signin import accounts_for_tests
from core.api.tools import call as tools_call
from core.api.tools import declared_tools
from core.api.server import waiting

class Calls:
    """The part of the handler that answers the API's calls."""
    def v_health(s, m, parts, q, me): return s.send(200, {"ok": True, "version": endpoint.VERSION, "operator": keys.OPERATOR})   # clients derive seed ids from operator
    def v_get_bytes(s, m, parts, q, me):
        # No Authorization and Sec-Fetch-Site same-origin (the sign-in cookie is SameSite=Strict too): the signed-in person reads, with the
        # same core_may_see as the node, never wider; no live cookie, or any other site: read as "all".
        own = not s.headers.get("Authorization") and s.headers.get("Sec-Fetch-Site") == "same-origin"
        who = s.caller(required=False, session=own)
        ct, b, csp = records_bytes.get_bytes(who, transaction.U(parts[1]))
        # anything served from here runs sandboxed if a browser opens it: no page reaches the frame's origin or token
        hd = [("Content-Security-Policy", "sandbox allow-scripts")] + ([("Content-Security-Policy", csp)] if csp else [])
        if own and who is not None:              # a person's own read: only a raster image is shown inline, scripts never run;
            hd[0] = ("Content-Security-Policy", hd[0][1].split()[0])       # anything else is an attachment, never shown in place
            ct = ct.split(";")[0].strip().lower()                           # the canonical type, never the stored string
            if ct not in records_bytes.BYTES_INLINE: ct = "application/octet-stream"; hd.append(("Content-Disposition", "attachment"))
            hd.append(("Cache-Control", "private, no-store"))
        return s.send(200, raw=b, ctype=ct, headers=hd)
    def v_whoami(s, m, parts, q, me):
        result = nodes.whoami(me, q)
        result["session_tools"] = sorted(context.SESSION_WORKERS.get(me, ()))
        return s.send(200, result)
    def no_dry(s, dry):                         # the two doors: a person made over several transactions, or a sealed link, has no dry run
        if dry: raise errors.Fail(400, "dry_run is not for this door: its act spans several transactions, or seals a link")
    def v_test_new(s, m, parts, q, me): a, rid, dry = s.wbody(); s.no_dry(dry); return s.send(201, accounts_for_tests.test_new(a, rid))   # from the owner's own credential
    def v_test_list(s, m, parts, q, me): return s.send(200, accounts_for_tests.test_accounts())
    def v_test_enter(s, m, parts, q, me): a, rid, dry = s.wbody(); s.no_dry(dry); return s.send(200, accounts_for_tests.test_enter(parts[1], rid))
    def v_get_node(s, m, parts, q, me): return s.send(200, used.opened(me, nodes.get_node(me, transaction.U(parts[1]), q)))
    def v_get_revision(s, m, seg, q, me):                 # GET /v1/node/<id>/rev/<rev>: door() counts segments, so the third is read here
        if seg[2] != "rev": raise errors.Fail(404, "no such call")
        return s.send(200, nodes.get_revision(me, transaction.U(seg[1]), seg[3]))
    def v_get_nodes(s, m, parts, q, me): return s.send(200, nodes.get_nodes(me, q))
    def wbody(s):
        """a write door's body, less request_id and dry_run (every write door reads both) and less expect: the person the page was
        loaded for, checked here, before a write or a kept answer"""
        b = s.jbody()
        if not isinstance(b, dict): raise errors.Fail(400, "the body is a JSON object")
        connections_calls.expected(b, s._me)
        rid, dry = b.pop("request_id", None), b.pop("dry_run", False)
        if not isinstance(dry, bool): raise errors.Fail(400, "dry_run is true or false")
        return b, rid, dry
    def v_put_node(s, m, parts, q, me): b, rid, dry = s.wbody(); return s.send(200 if dry else 201, batch.write(me, [dict(b, op="node")], rid=rid, dry=dry)[0])
    def v_node_now(s, m, seg, q, me):                     # PUT /v1/node/<id>/now: door() counts segments, so the third is read here
        if seg[2] != "now": raise errors.Fail(404, "no such call")
        b, rid, dry = s.wbody(); s.no_dry(dry); return s.send(200, life.set_now(me, transaction.U(seg[1]), b))
    def v_edit_node(s, m, parts, q, me): b, rid, dry = s.wbody(); return s.send(200, batch.write(me, [dict(b, op="edit", id=parts[1])], rid=rid, dry=dry)[0])
    def v_link(s, m, parts, q, me): b, rid, dry = s.wbody(); return s.send(200 if dry else 201, batch.write(me, [dict(b, op="link")], rid=rid, dry=dry)[0])
    def v_unlink(s, m, parts, q, me): b, rid, dry = s.wbody(); return s.send(200, batch.write(me, [dict(b, op="unlink")], rid=rid, dry=dry)[0])
    def v_fact(s, m, parts, q, me): b, rid, dry = s.wbody(); return s.send(200 if dry else 201, batch.write(me, [dict(b, op="fact")], rid=rid, dry=dry)[0])
    def v_batch(s, m, parts, q, me):
        b, rid, dry = s.wbody(); ops = b.get("ops")
        if not isinstance(ops, list) or not ops: raise errors.Fail(400, "batch needs ops: a non-empty list")
        return s.send(200, {"results": batch.write(me, ops, rid=rid, dry=dry)})
    def v_tool(s, m, p, q, me):
        """POST /v1/tool {name, args, expect?}: one declared tool run as the signed-in person, through the function tools/call runs (same
        caller, rights, placeholders, existing), no collection and no session; its answer is the result object tools/call answers.
        Only a declared tool offered to this caller; a core call is refused here: it has its own door."""
        b = s.jbody(); connections_calls.expected(b, me)
        if set(b) - {"name", "args", "attest"}: raise errors.Fail(400, "the body is {name, args, attest?, expect?}")
        name, args = b.get("name"), b.get("args", {})
        if not isinstance(name, str) or not name: raise errors.Fail(400, "name: the declared tool to run")
        if not isinstance(args, dict): raise errors.Fail(400, "args is an object")
        if "attest" in b:
            if b["attest"] is not True or "submission" in args or name not in context.SESSION_WORKERS.get(me, ()):
                raise errors.Fail(400, "session attestation unavailable")
            offer = declared_tools.declared(me).get(name)
            if not offer or "submission" not in offer[0]["input_schema"].get("required", ()):
                raise errors.Fail(400, "no declared submission input")
            at = int(time.time())
            proof = nodes.session_submission(me, offer[0]["id"], args, at)
            args = dict(args, submission=str(at) + "." + proof)
        return s.send(200, tools_call.run_tool(me, name, args))
    def v_count(s, m, parts, q, me): return s.send(200, nodes.count(me, q))
    def v_put_bytes(s, m, parts, q, me):
        a, rid, dry = s.wbody()
        return s.send(201 if len(parts) == 1 and not dry else 200, records_bytes.put_bytes(me, transaction.U(parts[1]) if len(parts) == 2 else None, a, rid, dry))
    def v_search(s, m, parts, q, me): return s.send(200, search.search(me, q))
    def v_find(s, m, p, q, me): return s.send(200, find.find(me, q))
    def v_walk(s, m, parts, q, me): return s.send(200, search.walk(me, q))
    def v_sum(s, m, ps, q, me): return s.send(200, tally.sum_(me, q))
    def v_tally(s, m, ps, q, me): return s.send(200, tally.tally(me, q))
    def v_stream(s, m, parts, q, me): return waiting.stream(s, me, q)
    def v_claim(s, m, parts, q, me):
        budget.no_limited("claim")
        a, rid, dry = s.wbody(); r = claim.claim(me, a, rid, dry); return s.send(200, r) if r else s.send(204, raw=b"", ctype="application/json")
    def v_done(s, m, parts, q, me): budget.no_limited("finish"); a, rid, dry = s.wbody(); return s.send(200, claim.done(me, a, rid, dry))
    def v_apply(s, m, parts, q, me): a, rid, dry = s.wbody(); return s.send(200, releases.apply(me, a, rid, dry))
    def v_vouch(s, m, parts, q, me):   # the operator's own hand only; never a worker's or a script's token
        if getattr(s, "_agent", None): raise errors.Fail(403, "a token minted for an agent (%s) may not vouch" % s._agent)
        vb, rid, dry = s.wbody(); n = transaction.U(vb.get("node"), "node"); rv = vb.get("rev")
        if isinstance(rv, bool) or not isinstance(rv, int): raise errors.Fail(400, "rev: the revision you read and vouch for (S1)")
        try: out = requests.once(me, lambda c: {"node": n, "rev": c.execute("SELECT core_vouch(%s, %s)", (n, rv)).fetchone()[0], "vouched": True}, rid, dry, vb)
        except psycopg.Error as e: raise errors.db_fail(e, me, [n]) from e
        return s.send(200, out)
    def v_setting(s, m, parts, q, me):   # a core setting (worker_on, broker_identity); the operator's own hand only
        cred = getattr(context.AGENT, "cred", None)                           # a sign-in session (the cookie alone: AGENT.cred "s", set by
        own = isinstance(cred, tuple) and len(cred) == 2 and cred[0] == "s" and s._agent == context.BROWSER_CLAIM   # caller()) is the person's own
        if getattr(s, "_agent", None) and not own:                    # hand: core_setting_set decides (core_is_operator: a member stepped up);
            vb, rid, dry = s.wbody()                                  # a signed statement's agent claim, "browser" too, is not
            if vb.get("key") == "write_rules_enforce" and s._agent != context.TASK_AGENT: return s.v_setting_brake(me, vb, rid, dry)
            raise errors.Fail(403, "a token minted for an agent (%s) may not change a core setting" % s._agent)
        vb, rid, dry = s.wbody(); k = vb.get("key")
        if not isinstance(k, str) or "value" not in vb: raise errors.Fail(400, "key and value: a core setting (worker_on, broker_identity) and its value")
        v = json.dumps(vb["value"])
        def put(c):
            if k == "write_rules_enforce":   # enforcing open or connector keeps every lift the rows give,
                miss = c.execute("SELECT core_write_missing_lifts(%s::jsonb, %s::text[])", (v, list(own_keys.KINDS))).fetchone()[0]   # per kind
                if miss: raise errors.Fail(409, "enforcing these classes would drop lifts the open fence gives today; missing: " + ", ".join(miss))
            c.execute("SELECT core_setting_set(%s, %s::jsonb)", (k, v)); return {"key": k, "value": vb["value"]}
        try: out = requests.once(me, put, rid, dry, vb)
        except psycopg.Error as e: raise errors.db_fail(e, me, []) from e
        settings._SETTINGS[1] = 0.0                       # in effect at once in this process; other replicas within SETTING_TTL_S
        return s.send(200, out)
    def v_setting_brake(s, me, vb, rid, dry):
        """the write-rules brake, for a token minted for an agent (a task's token never reaches it: 403 before): value is the list
        wanted, and every class not in it is taken off; reason: why, 3-400 characters. A value that is not a list of names, a reason
        that is not text, or a value that keeps every class is 400 here. core_write_enforce_off then decides: a bounded session is
        always refused (403); once the operators have their group it refuses every caller (403), so then only whoever runs the
        database changes the list; before that only a member of the operator's group, or an agent acting for one, takes classes off
        (403 for anyone else, open persons and connectors included). It never puts one on: a class in value that is off stays off
        (the answer's after says so). In effect at once in this process and in the database (link_rights); other replicas'
        open_guard within SETTING_TTL_S"""
        v, why = vb.get("value"), vb.get("reason")
        if not (isinstance(v, list) and all(isinstance(x, str) for x in v)): raise errors.Fail(400, "value: the list of session classes to keep on")
        if not isinstance(why, str): raise errors.Fail(400, "reason: why the classes go off (3 to 400 characters)")
        off = [x for x in settings.WRITE_CLASSES if x not in v]
        if not off: raise errors.Fail(400, "value keeps every class: nothing to take off")
        try: out = requests.once(me, lambda c: c.execute("SELECT core_write_enforce_off(%s::text[], %s)", (off, why)).fetchone()[0], rid, dry, vb)
        except psycopg.Error as e: raise errors.db_fail(e, me, []) from e
        settings._SETTINGS[1] = 0.0
        return s.send(200, dict(out, key="write_rules_enforce", effect_s=settings.SETTING_TTL_S))
    def v_setting_get(s, m, parts, q, me):   # one core setting {key, value, default}, the operator (and its agents) only
        k = q.get("key", [None])[0]
        if not isinstance(k, str) or not k: raise errors.Fail(400, "key: a core setting's name")
        try:
            with transaction.tx(me) as c: out = c.execute("SELECT core_setting_get(%s)", (k,)).fetchone()[0]
            # unset: the one in effect, the deploy's where it names one. Read outside the caller's transaction: it may open one of its own
            if out.get("value") is None: out = dict(out, value=settings.core_setting(k))
            if k == "write_rules_enforce":         # a lift that went after the classes were set shows here
                with transaction.tx(me) as c:
                    out = dict(out, missing=c.execute("SELECT core_write_missing_lifts(%s::jsonb, %s::text[])",
                                                      (json.dumps(out.get("value")), list(own_keys.KINDS))).fetchone()[0])
        except psycopg.Error as e: raise errors.db_fail(e, me, []) from e
        return s.send(200, out)
    def v_sign(s, m, parts, q, me):
        if s._agent == context.TASK_AGENT: raise errors.Fail(403, "a task may not press a signed act")   # a signature is a person's own press
        a, rid, dry = s.wbody(); return s.send(200, signed.sign(me, a, rid, dry))
    def v_erase(s, m, parts, q, me):
        if s._agent == context.TASK_AGENT: raise errors.Fail(403, "a task may not press a signed act")   # a signature is a person's own press
        a, rid, dry = s.wbody(); return s.send(200, signed.erase(me, a, rid, dry))
