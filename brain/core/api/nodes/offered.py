"""Into which Groups others ask me, and what waits for my yes. Which it is the database decides (core/sql/access/joining.sql)."""

from core.api.request.transaction import as_caller


def waiting(caller):
    """* Each thing with who gives it, the newest first. My yes and my no are the operations accept and decline (operations.py)."""
    with as_caller(caller) as base:
        lines = base.execute('SELECT node, kind, title, gives, "by", name, picture, address, until, at FROM core_waits_for_me()')
        return {"waiting": [_line(line._asdict()) for line in lines]}


def _line(said):
    """name, picture and address are of whoever gives it."""
    giver = {field: said[field] for field in ("name", "picture", "address") if said[field] is not None}
    times = {field: said[field].isoformat() for field in ("until", "at") if said[field] is not None}
    title = {} if said["title"] is None else {"title": said["title"]}
    return {"node": str(said["node"]), "kind": said["kind"], **title, "gives": said["gives"], "by": {"id": str(said["by"]), **giver}, **times}
