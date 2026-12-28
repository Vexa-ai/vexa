"""What the core this tree carries takes at most, read from the core and never a number of its own."""
import sys
from types import SimpleNamespace

from pkg import OPEN
from .values import Refused


def core_automations():
    """what the installer asks of the pinned core's own language (core/api/language): its checks, its needs rule and its cap"""
    if OPEN not in sys.path:
        sys.path.append(OPEN)
    from core.api.language import automation_limits, check, forms, when
    return SimpleNamespace(MAX_CONDITIONS=forms.MAX_CONDITIONS, RAISE=automation_limits.RAISE, effective=automation_limits.effective, check_where=when.check_where,
                           check_automation=check.check_automation, check_mapping=check.check_mapping)


def core_max_conditions(core=None):
    """the core's MAX_CONDITIONS (core: what core_automations gives, the pinned core's when None)"""
    return (core or core_automations()).MAX_CONDITIONS


# Every condition list the compiler emits is held to the core's MAX_CONDITIONS (core/api/language/forms.py), so a package the core would
# refuse never ships.
def cap_conditions(owner, what, count, unit="values"):
    """refused when a list the compiler turns into one condition list holds more than the core takes"""
    most = core_max_conditions()
    if count > most:
        raise Refused("%s: %s has %d %s; the core takes at most %d conditions" % (owner, what, count, unit, most))


def cap_when(owner, what, when):
    """every all/any list of a predicate.v1 when or where, at any depth, held to the core's MAX_CONDITIONS"""
    if isinstance(when, dict) and len(when) == 1 and next(iter(when)) in ("all", "any"):
        items = next(iter(when.values()))
        if isinstance(items, list):
            cap_conditions(owner, "%s.%s" % (what, next(iter(when))), len(items), "conditions")
            for item in items:
                cap_when(owner, what, item)
