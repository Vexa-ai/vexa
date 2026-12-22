"""states_readings.py · the readings, alarms and facts behind the step that follows the finish time. Every states global is read as states.NAME at call time."""
import states


def open_alarm(sf):
    """the alarm fact not yet resolved, oldest-first over sf, or None"""
    alarm = None
    for x in sf:
        if states.fact_kind(x) == "pace_alarm": alarm = x
        elif states.fact_kind(x) == "resolved" and x["body"].get("rule") == "pace_alarm" and alarm: alarm = None
    return alarm


def moved(prev, fin, pe, pb, sha):
    return prev is None or (fin is None) != (pe is None) or (fin is not None and pe is not None and abs(fin - pe) >= 60000) or pb.get("scope_sha") != sha


def held(R, alarm, fin, pe, pat, wall, now):
    if alarm is not None and wall is not None and wall >= 1 and fin is not None and pe is not None:
        p = states._pace(R, fin, pe, now, pat)
        if p is not None and p >= R["clear_at"]: return [dict({"kind": "resolved", "rule": "pace_alarm", "finding": alarm.get("id"), "pace": p, "at": states.iso(now)}, **R["mark"])]
    return []


def named(cause, rs, prev, pb, M, by, now):
    """the keys the reading names: the changed ones (scope), else those that should be running (execution)"""
    old = {r[0]: r for r in pb.get("scope") or []}
    if cause == "scope": return [r[0] for r in rs if prev is not None and (r[0] not in old or old[r[0]] != r)]
    return [k for k in M["chain"] if not by[k].get("done") and (M["start"].get(k) is not None and M["start"][k] <= now)]


def approved_id(R, prev, pat, subject_facts, cf):
    """the newest fact since the last reading that cites an approval, or None"""
    pool = list(subject_facts or []) + [x for k in (cf or {}) for x in cf[k] or []]
    hit = [x for x in pool if (states.ms(x.get("at")) or 0) > (states.ms(prev.get("at")) or pat or 0) and states._cites(x, R)]
    return sorted(hit, key=lambda x: states.ms(x.get("at")) or 0)[-1].get("id") if hit else None


def slip_of(R, fin, base, b, cause, named):
    by = states.evaluate(R["slip"], {"finish": (fin - base) / 60000.0, "base": 0.0}) if R["slip"] is not None and fin is not None and base is not None else None
    if by is not None and by > R["slip_min"]:
        b["base"] = b["finish"]                                     # the slip is recorded: the finish is the new baseline
        return {"kind": "eta_slip", "at": b["at"], "from": states.iso(base), "to": b["finish"], "by_min": int(round(by)), "slip_cause": cause, "cards": named}
    if fin is not None and base is not None and fin < base: b["base"] = b["finish"]
    return None


def alarm_facts(R, ers, b, alarm, owner):
    """the alarm fact when the speed stayed under the limit for the readings, and the resolved fact when it cleared"""
    out = []
    paced = [x["body"] for x in ers if "pace" in x["body"]] + ([b] if "pace" in b else [])
    if alarm is None and "pace" in b and len(paced) >= R["readings"]:
        run = paced[-R["readings"]:]
        if all(p["pace"] < R["set_below"] for p in run):
            span = (states.ms(run[-1]["at"]) - (states.ms(run[0].get("window_from")) or states.ms(run[0]["at"]))) / 60000.0
            if span >= R["min_minutes"]:
                out.append(dict({"kind": "pace_alarm", "rule": "pace_alarm", "pace": [p["pace"] for p in run], "since": run[0].get("window_from") or run[0]["at"],
                            "at": b["at"], "owner": owner, "text": "Pace under %g for %d readings over %d min" % (R["set_below"], len(run), int(span))}, **R["mark"]))
    if alarm is not None and "pace" in b and b["pace"] >= R["clear_at"]:
        out.append(dict({"kind": "resolved", "rule": "pace_alarm", "finding": alarm.get("id"), "pace": b["pace"], "at": b["at"]}, **R["mark"]))
    return out


def last_reading(sf):
    ers = [x for x in sf if states.fact_kind(x) == "eta" and "scope_sha" in x["body"]]
    prev = ers[-1] if ers else None
    pb = prev["body"] if prev else {}
    return ers, prev, pb, (states.ms(pb.get("finish")) if prev else None), (states.ms(pb.get("at")) if prev else None)


def base_of(prev, pb, fin):
    base = states.ms(pb.get("base")) if prev else None
    return fin if base is None else base


def speed_due(prev, fin, pe, wall): return bool(prev and fin is not None and pe is not None and wall and wall >= 1)


def reading_fields(b, sp):
    fields = {"eta": b["finish"], "pace": b.get("pace")}
    if sp: fields["eta_slip"] = sp["by_min"]
    return fields


def set_speed(R, b, fin, pe, now, pat, pb):
    p = states._pace(R, fin, pe, now, pat)
    if p is not None: b["pace"] = p; b["window_from"] = pb.get("at")


def reading_fact(M, now, fin, base, cause, named, sha, rs):
    return {"kind": "eta", "at": states.iso(now), "finish": states.iso(fin) if fin is not None else None, "unsized": len(M["missing"]), "critical_path": M["chain"],
            "your_time_on_path": M["yourTime"], "delivered": {k: M["delivered"][k] for k in ("by_time", "by_count", "done", "total")},
            "base": states.iso(base) if base is not None else None, "slip_cause": cause, "cards": named, "scope_sha": sha, "scope": rs}


def slip_facts(R, sp, b, cause, named):
    if not sp: return []
    out = [dict(sp, **R["mark"])]
    if cause == "execution": out.append(dict({"kind": "incident", "what": "execution slip", "cards": named, "minutes": sp["by_min"], "at": b["at"]}, **R["mark"]))
    return out
