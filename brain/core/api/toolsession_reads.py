"""toolsession_reads.py · the two read steps that check their size before they run (get_many, find). Every toolsession global is read as toolsession.NAME at call time, because the offline checks reassign them."""
import toolsession


def run_get_many(me, inputs, reads):
    names = inputs.get("ids") if "ids" in inputs else inputs.get("keys")
    many = names if isinstance(names, list) else [x for x in str(names or "").split(",") if x]
    if len(many) > toolsession.GET_MANY_MAX:
        raise toolsession.server.Fail(400, "get_many: at most %d nodes" % toolsession.GET_MANY_MAX)
    return reads["get_many"](me, inputs)


def run_find(me, inputs, reads):
    lim = inputs.get("lim")
    if lim is not None and (isinstance(lim, bool) or not isinstance(lim, int) or not 1 <= lim <= toolsession.FIND_LIM_MAX):
        raise toolsession.server.Fail(400, "find: lim is 1 to %d" % toolsession.FIND_LIM_MAX)
    return reads["find"](me, inputs)
