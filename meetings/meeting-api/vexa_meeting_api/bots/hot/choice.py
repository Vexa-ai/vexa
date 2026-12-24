"""The choice: which run one launch gets from the rollout, why, and what the meeting row keeps of it.
A launch takes the first variant that admits it and whose percent bucket it falls in, else the default."""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from vexa_meeting_api.bots.hot.bounds import is_int
from vexa_meeting_api.bots.hot.run import resolve
from vexa_meeting_api.bots.hot.run_shape import IMAGE, IMAGE_RUN, KINDS, Run
from vexa_meeting_api.machinery.infra.storable import text

# why a launch got its run
REASONS = ("test_room", "user", "workspace", "everyone", "default", "off", "too_large", "stops_unknown", "confirm")


@dataclass
class Choice:
    run: Run
    reason: str                                   # one of REASONS
    rollout_rev: int
    stopped: dict = field(default_factory=dict)   # variants this launch would have had, and why their content is stopped
    launched: int = field(default_factory=lambda: int(time.time()))
    rollout_sha256: Optional[str] = None          # of the rollout's signed bytes

    def used(self) -> dict:
        """The rollout this launch was made by, for ``meetings.data.bot_hot_used``."""
        return {"rev": self.rollout_rev, "sha256": self.rollout_sha256}

    def record(self) -> dict:
        """``meetings.data.bot_hot``: variant, reason, revision, fingerprint, content, bundles, values."""
        r = self.run
        return {
            "variant": r.name, "reason": self.reason, "rollout_rev": self.rollout_rev,
            "fingerprint": r.fingerprint, "content": r.content, "launched": self.launched,
            **{k: ({"version": r.code[k][0], "sha256": r.code[k][1]["sha256"]} if r.code[k] else {"version": IMAGE})
               for k in KINDS},
            "join_policy": r.join_policy, "settings": r.settings,
            **({"settings_by_language": r.settings_by_language} if r.settings_by_language else {}),
            **({"problems": [text(p, 300) for p in r.problems[:20]]} if r.problems else {}),
            **({"stopped": self.stopped} if self.stopped else {}),
        }


def choose(doc: dict, *, user_id: int, platform: str, native_meeting_id: str,
           workspace_id: Optional[str] = None, stopped: Optional[dict] = None) -> Choice:
    """The launch's choice. ``stopped`` is the automatic stop's verdict, ``{content: why}``: a variant whose
    content is stopped is passed over, under whatever name, and a stopped default runs the image."""
    stopped = stopped or {}
    passed: dict = {}
    for variant in doc.get("variants") or []:
        why = _match(variant, doc, user_id=user_id, platform=platform, native_meeting_id=native_meeting_id,
                     workspace_id=workspace_id)
        if not why or _bucket(variant["name"], user_id, platform, native_meeting_id) >= variant["percent"]:
            continue
        run = resolve(doc, variant)
        if run.content in stopped:
            passed[run.name] = stopped[run.content]
            continue
        return Choice(run, why, doc["rev"], passed)
    run = resolve(doc, None)
    if run.content in stopped:
        passed[run.name] = stopped[run.content]
        run = IMAGE_RUN
    return Choice(run, "default", doc["rev"], passed)


def confirm(doc: Optional[dict], recorded: Any, stopped: Optional[dict]) -> tuple[Run, bool]:
    """What a bot that is starting runs now: the run recorded at its spawn as the rollout in force resolves
    it, never chosen again. Returns the run and whether it is the one recorded.

    The recorded variant runs only while the rollout holds it with the same fingerprint and it is not
    stopped; else the default; else the image. No rollout, ``off``, or an unknown verdict (None): the image."""
    recorded = recorded if isinstance(recorded, dict) else {}
    fingerprint = recorded.get("fingerprint")
    if not doc or doc.get("off") or stopped is None:
        run = IMAGE_RUN
    else:
        run = _recorded_run(doc, recorded.get("variant"))
        if run is None or run.fingerprint != fingerprint or run.content in stopped:
            run = resolve(doc, None)
            if run.content in stopped:
                run = IMAGE_RUN
    same = run.fingerprint == fingerprint or (run.is_image and recorded.get("variant") in (None, IMAGE))
    return run, same


def newer_used(before: Any, given: dict) -> dict:
    """``meetings.data.bot_hot_used`` after one more launch: the newer of the meeting's own and the launch's.
    Called on the locked row, so a process still on an older revision never writes over a newer one."""
    if isinstance(before, dict) and is_int(before.get("rev")) and (
            before["rev"] > given["rev"] or before["rev"] == given["rev"] and before.get("sha256")):
        return before
    return given


def _match(variant: dict, doc: dict, *, user_id: int, platform: str, native_meeting_id: str,
           workspace_id: Optional[str]) -> Optional[str]:
    """Why ``variant`` admits this launch (test_room, user, workspace, everyone), or None."""
    m = variant.get("match") or {}
    if m.get("platforms") and platform not in m["platforms"]:
        return None
    if m.get("test_rooms") and any(r.get("platform") == platform and r.get("native_meeting_id") == native_meeting_id
                                   for r in doc.get("test_rooms") or []):
        return "test_room"
    if user_id in (m.get("users") or []):
        return "user"
    if workspace_id and workspace_id in (m.get("workspaces") or []):
        return "workspace"
    return "everyone" if m.get("everyone") else None


def _bucket(name: str, user_id: int, platform: str, native_meeting_id: str) -> int:
    """0..99, a stable hash of variant, person and meeting: the same meeting asked again lands the same way."""
    h = hashlib.sha256(f"{name}|{user_id}|{platform}|{native_meeting_id}".encode()).digest()
    return int.from_bytes(h[:4], "big") % 100


def _recorded_run(doc: dict, name: Optional[str]) -> Optional[Run]:
    """The variant ``name`` (or "default") as the rollout holds it now; None when it no longer does."""
    variant = next((v for v in doc.get("variants") or [] if v.get("name") == name), None)
    return resolve(doc, variant) if variant is not None or name == "default" else None
