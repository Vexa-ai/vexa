"""A run: one variant of the rollout (or its default) resolved to the code and values a bot would
run."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.bots.hot.bounds import BOUNDS, SETTING_BOUNDS, normalize, normalize_by_language
from vexa_meeting_api.bots.hot.run_shape import IMAGE, KINDS, Run


def resolve(doc: dict, variant: Optional[dict]) -> Run:
    """``variant`` of the rollout ``doc`` as a run; None is the default. What a variant does not name is
    the default's. A bundle the rollout does not hold becomes a problem and the image's runs."""
    default = doc.get("default") or {}
    src = {**default, **{k: v for k, v in (variant or {}).items() if v is not None}}
    code, problems = _code(doc, src)
    policy, p1 = normalize(src.get("join_policy"), BOUNDS, "join_policy")
    settings, p2 = normalize(src.get("settings"), SETTING_BOUNDS, "settings")
    by_language, p3 = normalize_by_language(src.get("settings_by_language"), "settings_by_language")
    return Run(variant["name"] if variant else "default", code, policy, settings, by_language, problems + p1 + p2 + p3)


def _code(doc: dict, src: dict) -> tuple[dict, list[str]]:
    """The artifact of each kind that ``src`` names, and a problem for each it names wrongly."""
    problems: list[str] = []
    code: dict = {}
    for kind in KINDS:
        version = src.get(kind) or IMAGE
        artifact = (doc.get("artifacts") or {}).get(version) if version != IMAGE else None
        if version != IMAGE and (not artifact or artifact.get("kind") != kind):
            problems.append(f"{kind} {version}: not a {kind} artifact of the rollout; the image's runs")
            artifact = None
        code[kind] = (version, artifact) if artifact else None
    return code, problems
