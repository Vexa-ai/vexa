"""automations_check.py · the pieces of check_automation (trigger, run, steps, needs, origin). Every automations global is read as automations.NAME at call time."""
import automations


def trigger_every(t):
    automations._keys(t, ("every",), ("every", "for_each", "retry"), "trigger")
    if not automations.is_int(t["every"]) or t["every"] < 1: raise automations.Bad("every is a whole number of seconds (its bounds: the Limits record)")
    if "retry" in t and (not automations.is_int(t["retry"]) or t["retry"] < 60): raise automations.Bad("retry is a whole number of seconds, at least 60")
    if "retry" in t and "for_each" in t: raise automations.Bad("retry is for a schedule without for_each")
    if "for_each" in t: automations._for_each(t["for_each"])


def run_items(x):
    if "items" in x and (x["items"] != 0 or not automations.is_int(x["items"]) or x["state"] != "done" or "item" in x or x.get("wrote", 0) != 0):
        raise automations.Bad("items is 0, on a done run of a schedule slot that found no node: no item, wrote 0")   # 12 Dec 2026
    if "item" not in x and "items" not in x: raise automations.Bad("run needs item")


def run_tail(x):
    if "ok" in x and not isinstance(x["ok"], bool): raise automations.Bad("ok is true or false")
    if "writes" in x and (not automations.is_int(x["writes"]) or x["writes"] < 0): raise automations.Bad("writes is a whole number")
    if "wrote" in x and (not automations.is_int(x["wrote"]) or x["wrote"] < 0): raise automations.Bad("wrote is a whole number")
    if "wrote" in x and x["state"] != "done" and x["wrote"] != 0: raise automations.Bad("a refused or failed run wrote 0")
    if "error" in x and (not isinstance(x["error"], str) or len(x["error"]) > 500): raise automations.Bad("error is text of at most 500")
    if "retry" in x and x["retry"] is not True: raise automations.Bad("retry is true")


def aut_scope(b):
    if automations.is_account_scope(b["scope"]):                         # 12 Dec 2026: the collection at <key> in any person's own account group's key space
        automations._s(b["scope"]["account"], automations.FIELD, "scope account")
        if not (isinstance(b["trigger"], dict) and "on" in b["trigger"] and "grant" not in b["trigger"]):
            raise automations.Bad("an account scope is for an event trigger (on), not a schedule or a grant trigger")
    elif not (isinstance(b["scope"], str) and (automations.UUID.match(b["scope"]) or automations.SEED.match(b["scope"]))):
        raise automations.Bad("scope is a node id, a @seed: key or {account: <key>}")


def aut_steps(b, k):
    if not isinstance(b[k], list) or not b[k]: raise automations.Bad("%s has at least one step (its top: the Limits record)" % k)
    for i, s in enumerate(b[k]):
        if k == "on_fail" and isinstance(s, dict) and "when" in s:   # {when, step}: the step runs only when its when is true (failure.*)
            automations._keys(s, ("when", "step"), ("when", "step"), "%s[%d]" % (k, i)); automations._when(s["when"], 1, "%s[%d] when" % (k, i)); s = s["step"]
            if not isinstance(s, dict) or s.get("action") not in automations.GUARDED: raise automations.Bad("%s[%d]: a step under a when is one of %s" % (k, i, str(automations.GUARDED)))
        automations._step(s, "%s[%d]" % (k, i))


def aut_period(b):
    """19 Dec 2026: a create keyed by {period} runs only under an every() trigger of whole minutes, so its key is the start of a slot"""
    e = b["trigger"].get("every") if isinstance(b.get("trigger"), dict) else None
    for k in ("steps", "on_fail"):
        for i, st in enumerate(b.get(k) or []):
            if isinstance(st, dict) and "when" in st and "step" in st: st = st["step"]
            if not (isinstance(st, dict) and st.get("action") == "create" and automations.is_period(st.get("key"))): continue
            if not automations.is_int(e): raise automations.Bad("%s[%d]: a create keyed by period runs only under an every() trigger" % (k, i))
            if e % 60: raise automations.Bad("%s[%d]: a create keyed by period needs an every of whole minutes (its key is the slot's start to the minute)" % (k, i))


def aut_needs(n):                                           # what this automation needs above the Limits record's values (within)
    if not isinstance(n, dict) or not n: raise automations.Bad("needs is an object of limit names")
    for k, v in n.items():
        automations._s(k, automations.FIELD, "needs name")
        if not automations.is_int(v) or v < 1: raise automations.Bad("needs.%s is a whole number, at least 1" % k)


def aut_items(b, k, st):
    at = next(i for i, x in enumerate(b.get(k) or []) if x is st or (isinstance(x, dict) and x.get("step") is st))   # review 3 #4: this step, by identity
    if k == "on_fail": raise automations.Bad("each_linked items is for steps, never on_fail")
    if automations._copies(st, "answer"): raise automations.Bad("a step with each_linked items copies no answer (its next items run without the request)")
    before = (b.get("steps") or [])[:at]                       # review 2 #4: the require steps a next item runs again
    if any(isinstance(x, dict) and x.get("action") == "require" and automations._copies(x, "answer") for x in before):
        raise automations.Bad("a require step before a step with each_linked items copies no answer (its next items run it again without the request)")


def on_fact(b, fk): return b["trigger"].get("on") == "fact" and b["trigger"].get("fact_kind") == fk


def aut_origin(b):
    if automations.copied_of(b) and not on_fact(b, "hook") and not (on_fact(b, "mapped") and automations.copied_of(b, automations.MAPPED_PERSON)) and not automations.own_person_slot(b):
        raise automations.Bad("a create filed in an account named by a copied Person runs only on the broker's hook fact, on a mapped fact copying "
                  "fact.fields.person (a per_person mapping's, which the worker writes), or on a for_each {kind: Person, grant} schedule "
                  "copying the slot's own Person (node) under that same grant (rule 23)")
    if automations.maps(b) and not on_fact(b, "hook"):
        raise automations.Bad("a map step runs only on the broker's hook fact (a hook body is the only outside data a map reads)")
    if automations.grants(b) and not on_fact(b, "hook") and not (on_fact(b, "mapped") and automations.grants_to(b) == {automations.MAPPED_PERSON}):
        raise automations.Bad("a grant step runs only on the broker's hook fact, or on a mapped fact giving see to fact.fields.person (rule 24, cal.2)")
