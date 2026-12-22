"""states_items.py · reading one node, its waits, links and facts into an item. Every states global is read as states.NAME at call time."""
import states


def end_of(l, types, ab):
    e = l.get("node") or {}; eb = states.body(e); ET = states.terms_of(types.get(eb.get("kind")))
    w = {"key": l.get("id"), "kind": eb.get("kind")}
    sk = (ET.get("state") or [None])[0]
    if sk: w[sk] = states.state_in(ET, eb) or eb.get(sk)
    for k in ET.get("end_fields") or []: w[k] = eb.get(k)
    w["answered"] = bool(ab.get(l.get("id")))
    return w


def waited_on(links, L, types, waiters):
    """the live waits_on links into the node -> (how many are from waiters' kinds, {kind: count})"""
    win = 0; byk = {}
    for l in links:
        if l.get("kind") == L.get("waits_on") and l.get("dir") == "in":
            eb = states.body(l.get("node") or {})
            if states.state_in(states.terms_of(types.get(eb.get("kind"))), eb) not in (states.terms_of(types.get(eb.get("kind"))).get("dropped") or []):
                byk[eb.get("kind")] = byk.get(eb.get("kind"), 0) + 1
                if eb.get("kind") in waiters: win += 1
    return win, byk


def waiters_of(t):
    """the kinds any of the Type's checks names as waiters"""
    waiters = set()
    for r in states.rules_of(t): waiters.update(r.get("waiters") or [])
    return waiters


def in_kinds(links, L):
    return sorted({states.body(l.get("node") or {}).get("kind") for l in links if l.get("kind") == L.get("in") and l.get("dir") == "out"} - {None})


def group_links(T, L): return {g: L.get((x or {}).get("members")) for g, x in (T.get("groups") or {}).items() if isinstance(x, dict)}


def of_kinds(links, G):
    return sorted({eb_k for l in links if l.get("dir") == "out" for eb_k in [states.body(l.get("node") or {}).get("kind")]
                   if eb_k in G and G[eb_k] is not None and l.get("kind") == G[eb_k]})


def fact_dicts(n):
    return [{"id": x.get("id"), "kind": states.fact_kind(x), "at": x.get("at"), "body": x.get("body"), "source": x.get("source"), "by": x.get("by")}
            for x in n.get("facts") or []]
