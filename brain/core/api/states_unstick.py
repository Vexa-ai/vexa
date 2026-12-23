"""states_unstick.py · the reads behind decide_unstick. Every states global is read as states.NAME at call time."""
import states
import states_broken


def alive(x, rk, HB, why, lv, K):
    if str(x.get("source") or "").startswith(states.OWN_SOURCES): return False
    k = states.fact_kind(x); ev = states_broken.x_event(x)
    if rk and k == rk: return True
    if states.is_hb(HB, k, ev): return why not in (lv.get("no_heartbeat_after") or [])
    return k in K


def entered(item, cur):
    moves = sorted([x for x in item["facts"] if states.fact_kind(x) == "state" and (x.get("body") or {}).get("to") == cur and states.ms(x.get("at")) is not None],
                   key=lambda x: states.ms(x["at"]))
    return (states.ms(moves[-1]["at"]), (moves[-1].get("body") or {}).get("rule")) if moves else (states.ms(item.get("updated_at")), None)
