from pkg import Flow, Move, Stage


# What a call left, written by an agent after the call. A call's summary and exchange only ever grow, so they are facts on the
# Meeting, each with its source; an action point is a record of its own on Flow `action`, About its call, so it can be done
# apart from it.
class action(Flow):
    """An action point from a call: Vexa suggests it, someone accepts it to do (or dismisses it); it waits while it is on
    someone outside the group; then it is done."""
    suggested = Stage("active", start=True)
    todo = Stage("active")
    waiting = Stage("resting")
    done = Stage("final")
    dismissed = Stage("final")
    accept = Move(frm="suggested", to="todo")
    dismiss = Move(frm="suggested", to="dismissed")
    wait = Move(frm="todo", to="waiting")
    resume = Move(frm="waiting", to="todo")
    finish = Move(frm=["todo", "waiting"], to="done", by="FinishAction")   # done only with proof in the brain: finish_action links it; no tick
