from pkg import Flow, Move, Stage


class agent_job(Flow):
    """One unit of agent work: it waits until an agent takes it, then is done or failed. A claim left too long goes back to
    waiting, so a machine that sleeps mid-job never holds it. A page ref's job is one per caller, ref and intent (use_ref keys it):
    done or failed, it rests, and the next paste of the same ref runs it again (again: back to waiting), its runs in its History.
    closed ends one for good. Each move is a tool named <move>_agent_job (claim_agent_job, finish_agent_job); a move, as every
    tool that edits a record, also takes that record's rev, the one read last, and is refused when the record changed since."""
    waiting = Stage("active", start=True)
    claimed = Stage("active", stall=1)   # hours: past it a claim is stuck and may be handed back; the 90 s of beat is what the page shows
    done = Stage("resting")
    failed = Stage("resting")
    closed = Stage("final")
    claim = Move(frm="waiting", to="claimed", lease="take")
    release = Move(frm="claimed", to="waiting", lease="end")
    finish = Move(frm="claimed", to="done", lease="end")
    fail = Move(frm="claimed", to="failed", lease="end")
    again = Move(frm=["done", "failed"], to="waiting")
    close = Move(frm=["waiting", "done", "failed"], to="closed")
