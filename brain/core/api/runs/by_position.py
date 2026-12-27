"""The worker's window of the change stream by position (core/sql/reading/stream-read.sql), beside its window of transactions (triggers.py).

A window by position is {"pos": True, "lo": the last position read, "floor": rows of transactions below it were read the old way, up to the
position "floor_upto", "t", "hi"}.
Its events keep their fact id as their id, so a run's id does not change with the way the stream is read; the frontier and each identity's
place are positions. The worker moves between the two ways only where a window begins, and only where neither loses or repeats a row:
to positions from a window that begins at a transaction's start (core_change_from), back once core_change_back finds the old stream would
give no row read already. The place it keeps says both: the position, and the transaction the old stream would start from."""
import datetime

from core.api.records import changes
from core.api.request import transaction


def moved(op, w, kept):
    """w, a window about to begin, in the way the database reads now. kept: the body of the place this process starts from, given for its
    first window only. Its position is data like any other, so on a copy restored onto another server it is still the place"""
    with transaction.tx(op) as cn:
        on = changes.by_pos(cn)
        if on and not w.get("pos") and not w.get("frm"):
            if kept and str(kept.get("pos", "")).lstrip("-").isdigit():   # the place this process starts from was kept by position: it is the mark
                return {"pos": True, "lo": int(kept["pos"]), "floor": kept.get("floor"), "floor_upto": kept.get("floor_upto"), "t": w["t"], "hi": None}
            after, floor, upto = cn.execute("SELECT after, floor::text, upto FROM core_change_from(%s::numeric)", (w["lo"],)).fetchone()
            if after is not None: return {"pos": True, "lo": after, "floor": floor, "floor_upto": upto, "t": w["t"], "hi": None}
        if not on and w.get("pos"):
            lo = changes.back(cn, w, w["lo"])
            if lo is not None: return {"lo": lo, "frm": 0, "t": w["t"], "hi": None}
    return w


def top(op, w, lim):
    """-> (hi, th, full) of a window just begun, as changes.top answers for a window of transactions"""
    if not w.get("pos"): return changes.top(op, w["lo"], lim)
    with transaction.tx(op) as cn: hi, more = cn.execute("SELECT hi, more FROM core_change_top(%s, %s)", (w["lo"], lim)).fetchone()
    return hi, datetime.datetime.now(datetime.timezone.utc).isoformat(), bool(more)


def read(caller, w, after, nodes, lim):
    """one read of a window by position as caller: the events in (after, hi]; where it got to is kept in w["scan"] for full() and last()"""
    nodes = [transaction.U(x, "nodes") for x in nodes] if nodes else None
    with transaction.tx(caller) as cn: ev, upto, n = changes.read_at(cn, after, w["hi"], w.get("floor"), nodes, lim)
    w["scan"] = (upto if upto is not None else after, n)
    return ev


def full(w, evs, lim):
    """whether the last read stopped at lim and the window may hold more"""
    return w["scan"][1] == lim if w.get("pos") else len(evs) == lim


def last(w, evs):
    """where the next read of the same identity begins"""
    return w["scan"][0] if w.get("pos") else evs[-1]["id"]


def key(e):
    """the order of the events of a window: position, or fact id"""
    return e.get("pos", e["id"])


def following(w):
    """the window after w by position"""
    held = w.get("floor") is not None and w.get("floor_upto") is not None and int(w["hi"]) < int(w["floor_upto"])
    return {"pos": True, "lo": w["hi"], "floor": w["floor"] if held else None, "floor_upto": w["floor_upto"] if held else None, "t": w["th"], "hi": None,
            **({"back_since": w["back_since"]} if "back_since" in w else {})}   # the way back keeps asking from its first try


def place(op, w):
    """what the kept place says of a window by position: the position, and for a program that reads only transactions, where to start"""
    with transaction.tx(op) as cn: lo = cn.execute("SELECT core_change_lo(%s, %s::numeric)::text", (w["lo"], w.get("floor"))).fetchone()[0]
    return {"lo": lo, "pos": w["lo"], "floor": w.get("floor"), "floor_upto": w.get("floor_upto")}
