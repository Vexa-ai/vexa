"""The rollout: the one signed document that says what launches run (bot-hot-rollout.v1), and the rule
that it is taken whole or not at all."""
from __future__ import annotations

import jsonschema

from vexa_meeting_api.bots.hot.bounds import SCHEMA, not_hot
from vexa_meeting_api.bots.hot.choice import Choice
from vexa_meeting_api.bots.hot.launch_config import LONG_LINK, encode, fits
from vexa_meeting_api.bots.hot.run import resolve
from vexa_meeting_api.bots.hot.run_shape import IMAGE
from vexa_meeting_api.machinery.infra.storable import is_storable

ROLLOUT_KEY = "rollout.json"
ROLLOUT_SCHEMA = "bot-hot-rollout.v1"
# How soon a new rollout, "off" included, reaches new launches on each replica: a read that began just
# before the publish returns the old one, the next comes ROLLOUT_TTL_S after it ended, and each takes at
# most the signed file's deadline. A failed read in between adds that deadline and ROLLOUT_RETRY_S.
ROLLOUT_TTL_S = 15.0
ROLLOUT_RETRY_S = 1.0

_ROLLOUT = jsonschema.Draft202012Validator({**SCHEMA, "$ref": "#/$defs/Rollout"})


def usable(doc: dict) -> None:
    """Raises ValueError on a rollout that not every launch could be made from, so that the last
    good one stays. One that says ``off`` needs nothing else to be right."""
    if doc.get("off") is True:
        return
    if not is_storable(doc):
        raise ValueError("a text in it that the database can't store")             # a launch's record would fail the spawn
    _meets_contract(doc)
    _names_are_distinct(doc)
    for run in (*(resolve(doc, v) for v in doc["variants"]), resolve(doc, None)):
        for where in not_hot(run):
            raise ValueError(f"{run.name}: {where} is set by the deployment's environment, never by a rollout")
        if run.problems:
            raise ValueError(f"{run.name}: {run.problems[0]}")
        if not fits(encode(Choice(run, "default", doc["rev"]), lambda key: "x" * LONG_LINK)):
            raise ValueError(f"{run.name}: its configuration is too large")


def _meets_contract(doc: dict) -> None:
    """The rollout against ``SCHEMA``'s Rollout; raises with the path and the rule broken."""
    for e in _ROLLOUT.iter_errors(doc):
        raise ValueError(f"{e.json_path}: not the contract's ({e.validator})")     # where and which rule, not what stands there


def _names_are_distinct(doc: dict) -> None:
    """No two variants with one name, and none called "default" or "image": a stop goes by name."""
    names = [v["name"] for v in doc["variants"]]
    if len({*names, "default", IMAGE}) != len(names) + 2:
        raise ValueError("two variants with one name")
