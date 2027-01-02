"""Who stands on whom."""
from installer import Refused


def by_use(uses):
    """`uses`: {name: the names it stands on}. The names, each after those it stands on. One that is used and not among them is left to the Brain"""
    left, out = sorted(uses), []
    while left:
        ready = next((name for name in left if not set(uses[name]) & set(left) - {name}), None)
        if ready is None: raise Refused("circle", "these stand on each other in a circle: " + ", ".join(left))
        out.append(ready)
        left.remove(ready)
    return out


def all_under(name, uses):
    """those it stands on, those these stand on, and on"""
    seen, todo = set(), list(uses.get(name, ()))
    while todo:
        one = todo.pop()
        if one in seen: continue
        seen.add(one)
        todo += uses.get(one, ())
    return seen
