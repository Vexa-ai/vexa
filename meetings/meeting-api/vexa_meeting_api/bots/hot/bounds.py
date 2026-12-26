"""The bounds a hot value must stay inside: the tables of the code that reads the values, loaded by
path so there is no copy here, and the check that holds a set of values to them."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from vexa_meeting_api.bots.hot.run_shape import Run
from vexa_meeting_api.machinery.infra.storable import is_storable_phrase


def _table(*rel: str) -> dict:
    """One table, found by walking up to the folder that holds ``meetings/<rel>``. Raises
    FileNotFoundError: a service without its tables does not start."""
    for parent in Path(__file__).resolve().parents:
        candidate = parent.joinpath("meetings", *rel)
        if candidate.is_file():
            return json.loads(candidate.read_text())
    raise FileNotFoundError(f"bounds table not found by path: {'/'.join(rel)}")


BOUNDS = _table("bot", "modules", "join", "src", "join-policy.bounds.json")
SETTING_BOUNDS = _table("bot", "hot", "settings.bounds.json")
SCHEMA = _table("shared", "contracts", "bot-hot.v1", "bot-hot.schema.json")

#: Two settings of which the first may not exceed the second, and how many units of the first one of the second is.
#: The bot takes the image's own values for both in the wrong order (meetings/bot/hot/README.md).
_ORDERED = (("teams", "sttRetryBaseMs", "sttRetryMaxMs", 1),
            ("transcription", "sttMinTimeoutMs", "sttTimeoutSec", 1000),
            ("transcription", "sttOverloadPauseBaseMs", "sttOverloadPauseMaxMs", 1),
            ("transcription", "quietVoiceRms", "silentSegmentRms", 1))
#: Set by the deployment for its bots too, so without a hot value its own is not known here.
_DEPLOYMENTS_OWN = frozenset({"sttTimeoutSec"})

MAX_LANGUAGES = 50
_LANGUAGE = re.compile(r"[a-z]{2,3}", re.ASCII)
_PER_LANGUAGE = {g: own for g, fields in SETTING_BOUNDS.items()
                 if (own := {n: b for n, b in fields.items() if b.get("per_language")})}


def normalize(values: Any, table: dict, what: str) -> tuple[dict, list[str]]:
    """The entries of ``values`` (group -> name -> value) inside ``table``'s bounds, and every one dropped."""
    out: dict = {}
    problems: list[str] = []
    if values is None:
        return out, problems
    if not isinstance(values, dict):
        return out, [f"{what}: not an object"]
    for group, given in values.items():
        fields = table.get(group)
        if fields is None or not isinstance(given, dict):
            problems.append(f"{what}.{group}: unknown group" if fields is None else f"{what}.{group}: not an object")
            continue
        knock_bound = fields.get("maxKnocks")
        knocks = 1
        if knock_bound:
            asked = given.get("maxKnocks")
            knocks = asked if _value_ok(knock_bound, asked) else knock_bound["default"]
        for name, value in given.items():
            bound = fields.get(name)
            if bound is None:
                problems.append(f"{what}.{group}.{name}: unknown")
            elif _value_ok(bound, value, knocks):
                out.setdefault(group, {})[name] = value
            else:
                problems.append(f"{what}.{group}.{name}={json.dumps(value)[:80]}: out of bounds")
    return out, problems


def normalize_settings(values: Any, what: str) -> tuple[dict, list[str]]:
    """The transcription and capture settings inside their bounds and in their order: a bot runs neither value of
    a pair in the wrong order, so both are dropped."""
    out, problems = normalize(values, SETTING_BOUNDS, what)
    for group, low, high, scale in _ORDERED:
        given, table = out.get(group, {}), SETTING_BOUNDS[group]
        if not {low, high} & given.keys() or (high in _DEPLOYMENTS_OWN and not {low, high} <= given.keys()):
            continue
        lower, upper = (given.get(name, table[name]["default"]) for name in (low, high))
        if lower > upper * scale:
            problems.append(f"{what}.{group}.{low}={lower}: above {high}={upper}")
            left = {name: value for name, value in given.items() if name not in (low, high)}
            out = {**{g: v for g, v in out.items() if g != group}, **({group: left} if left else {})}
    return out, problems


def normalize_by_language(values: Any, what: str) -> tuple[dict, list[str]]:
    """``settings_by_language`` (code -> group -> name -> value) held to the same table: only what it marks
    ``per_language``, at most MAX_LANGUAGES languages."""
    out: dict = {}
    problems: list[str] = []
    if values is None:
        return out, problems
    if not isinstance(values, dict) or len(values) > MAX_LANGUAGES:
        return out, [f"{what}: not an object of at most {MAX_LANGUAGES} languages"]
    for code, given in values.items():
        if not _LANGUAGE.fullmatch(code):
            problems.append(f"{what}.{code[:20]}: not a language code")
            continue
        own, dropped = normalize(given, _PER_LANGUAGE, f"{what}.{code}")
        problems += dropped
        if own:
            out[code] = own
    return out, problems


def not_hot(run: Run) -> list[str]:
    """The values of ``run`` that its table marks ``hot: false``: they change what a customer is billed or limited to, what
    is recorded or kept, or what people in the meeting are told, so only the deployment's environment sets them. Checked by
    name, whatever the value; the bot drops them from a launch too."""
    found = []
    for table, values, what in ((BOUNDS, run.join_policy, "join_policy"), (SETTING_BOUNDS, run.settings, "settings"),
                                *((SETTING_BOUNDS, own, f"settings_by_language.{code}")
                                  for code, own in run.settings_by_language.items())):
        for group, given in (values or {}).items():
            found += [f"{what}.{group}.{name}" for name in given if (table.get(group) or {}).get(name, {}).get("hot") is False]
    return found


def is_int(v: Any) -> bool:
    """A whole number; True and False are not."""
    return isinstance(v, int) and not isinstance(v, bool)


def _value_ok(b: dict, v: Any, knocks: int = 1) -> bool:
    """Whether ``v`` fits one bound. An int_list of waits is also held to its total over ``knocks`` knocks."""
    t = b["type"]
    if t == "bool":
        return isinstance(v, bool)
    if t in ("int", "number"):
        return ((is_int(v) or (t == "number" and isinstance(v, float) and math.isfinite(v)))
                and (("off" in b and v == b["off"]) or b.get("min", -math.inf) <= v <= b.get("max", math.inf)))
    if t == "enum":
        return isinstance(v, str) and v in b["values"]
    if t == "string_list":
        return isinstance(v, list) and len(v) <= b["max_items"] and all(
            isinstance(s, str) and len(s.strip()) >= b.get("item_min", 1) and len(s) <= b["item_max"]
            and is_storable_phrase(s) for s in v)
    if t == "int_list":
        if not isinstance(v, list) or len(v) > 20:
            return False
        if not all(is_int(n) and 0 <= n <= b.get("each_max", math.inf) for n in v):
            return False
        waits = sum(v[min(k, len(v) - 1)] for k in range(max(knocks - 1, 0))) if v else 0
        return waits <= b.get("total_max", math.inf)
    return False
