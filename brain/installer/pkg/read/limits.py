"""What the core this tree carries takes at most, read from the core and never a number of its own."""
import sys
from types import SimpleNamespace

from pkg.corepath import OPEN
from .values import Refused


# The most conditions one all/any list of a where or a when may hold: the core's own limit, MAX_CONDITIONS in core/api/language/forms.py,
# read from the pinned core (never a number of pkg's own). Every condition list the compiler emits is held to it at build time, so
# a package the core would refuse never ships (Documents 1.6.0 shipped a view.hide of 24 values, refused by the core until 1.6.1).
def core_automations():
    """what the installer asks of the pinned core's own language (core/api/language): its checks, its needs rule and its cap"""
    if OPEN not in sys.path:
        sys.path.append(OPEN)
    from core.api.language import bounds, check, forms, when
    return SimpleNamespace(MAX_CONDITIONS=forms.MAX_CONDITIONS, RAISE=bounds.RAISE, effective=bounds.effective, check_where=when.check_where,
                           check_automation=check.check_automation, check_mapping=check.check_mapping)


def core_max_conditions(core=None):
    """the core's MAX_CONDITIONS (core: what core_automations gives, the pinned core's when None)"""
    core = core or core_automations()
    return getattr(core, "MAX_CONDITIONS", 16)   # 16: the cap of every core that names no constant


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
