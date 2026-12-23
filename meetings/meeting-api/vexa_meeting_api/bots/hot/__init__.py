"""Hot bots: what each launch runs — its join module, its page capture script, its values.

Chosen per launch from ONE signed document the key's holder changes without a deploy, the rollout
(contract bot-hot.v1, read by ``store.py`` from the deployment's source, ``port.py``). A launch takes the FIRST variant whose
``match`` admits it and whose ``percent`` bucket it falls in (a stable hash of variant, person and
meeting: the same meeting asked again lands the same way), else the default. What a variant does not
name is the default's.

The choice goes to the bot in the environment variable ``VEXA_BOT_HOT_CONFIG`` (``Launch``), never inside
invocation.v1, and is written to ``meetings.data.bot_hot``. A bot that names a bundle asks again as it starts
(``POST /bots/internal/hot/launch``, ``confirm``): a bot that waited for capacity would otherwise start with expired
links, or run a bundle stopped since its spawn. It runs the bundles of that answer only, and the image's without one.
What the bot really ran comes back on its lifecycle events and lands in ``meetings.data.bot_hot_ran``, with ``joined`` once this bot was in the meeting;
``autostop.py`` reads the two. A launch clears both, and a meeting that is continued keeps them of the runs before
in ``meetings.data.bot_hot_before``.
``meetings.data.bot_hot_used`` is on the rows of a few launches (``HotBots.to_remember``): the rollout that was used. It only rises.

Off unless ``VEXA_BOT_HOT_SOURCE`` names a source (``port.py``). Off, with no rollout, or with the rollout's ``off`` set, nothing is sent and
nothing is written: the bot runs its image. Nothing here can fail a spawn.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

ENV_VAR = "VEXA_BOT_HOT_CONFIG"
IMAGE = "image"
KINDS = ("join", "capture")
# what a bot heard when it asked, as it started, what to run (``confirm``): the run recorded, another one, or no answer
CONFIRMS = ("same", "changed", "unanswered")
# from the join to the first audio the bot captured; or, while none has flowed, how long it has been in without any
AUDIO = ("audio_ms", "no_audio_ms")


# ── bounds: the tables of the code that reads the values, by path (no copy here) ─────────────────

def _table(*rel: str) -> dict:
    for parent in Path(__file__).resolve().parents:
        candidate = parent.joinpath("meetings", *rel)
        if candidate.is_file():
            return json.loads(candidate.read_text())
    raise FileNotFoundError(f"bounds table not found by path: {'/'.join(rel)}")


BOUNDS = _table("bot", "modules", "join", "src", "join-policy.bounds.json")
SETTING_BOUNDS = _table("bot", "hot", "settings.bounds.json")
SCHEMA = _table("shared", "contracts", "bot-hot.v1", "bot-hot.schema.json")


# control characters and halves of a surrogate pair: no phrase has them, and Postgres refuses a row with some of them
_UNSTORABLE = re.compile("[\x00-\x1f\ud800-\udfff]")


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _value_ok(b: dict, v: Any, knocks: int = 1) -> bool:
    t = b["type"]
    if t == "bool":
        return isinstance(v, bool)
    if t in ("int", "number"):
        return ((_is_int(v) or (t == "number" and isinstance(v, float) and math.isfinite(v)))
                and b.get("min", -math.inf) <= v <= b.get("max", math.inf))
    if t == "enum":
        return isinstance(v, str) and v in b["values"]
    if t == "string_list":
        return isinstance(v, list) and len(v) <= b["max_items"] and all(
            isinstance(s, str) and len(s.strip()) >= b.get("item_min", 1) and len(s) <= b["item_max"]
            and not _UNSTORABLE.search(s) for s in v)
    if t == "int_list":
        if not isinstance(v, list) or len(v) > 20:
            return False
        if not all(_is_int(n) and 0 <= n <= b.get("each_max", math.inf) for n in v):
            return False
        waits = sum(v[min(k, len(v) - 1)] for k in range(max(knocks - 1, 0))) if v else 0
        return waits <= b.get("total_max", math.inf)
    return False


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


_LANGUAGE = re.compile(r"[a-z]{2,3}", re.ASCII)
_PER_LANGUAGE = {g: own for g, fields in SETTING_BOUNDS.items()
                 if (own := {n: b for n, b in fields.items() if b.get("per_language")})}


def normalize_by_language(values: Any, what: str) -> tuple[dict, list[str]]:
    """``settings_by_language`` (code -> group -> name -> value) held to the same table: only what it marks
    ``per_language``, at most 50 languages."""
    out: dict = {}
    problems: list[str] = []
    if values is None:
        return out, problems
    if not isinstance(values, dict) or len(values) > 50:
        return out, [f"{what}: not an object of at most 50 languages"]
    for code, given in values.items():
        if not _LANGUAGE.fullmatch(code):
            problems.append(f"{what}.{code[:20]}: not a language code")
            continue
        own, dropped = normalize(given, _PER_LANGUAGE, f"{what}.{code}")
        problems += dropped
        if own:
            out[code] = own
    return out, problems


def not_hot(run: "Run") -> list[str]:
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


# ── what a launch runs ─────────────────────────────────────────────────────────────────────────

def content_sha256(bundles: dict, join_policy: dict, settings: dict, settings_by_language: dict) -> str:
    """SHA-256 of the canonical JSON (sorted keys, no white space, UTF-8) of a run's bundles, by kind, and its values."""
    what = {"bundles": bundles, "values": {"join_policy": join_policy or {}, "settings": settings or {},
                                           "settings_by_language": settings_by_language or {}}}
    return hashlib.sha256(json.dumps(what, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


@dataclass
class Run:
    """One variant (or the default), resolved: the code by artifact, the values held to their bounds."""

    name: str
    code: dict                       # {"join": (version, artifact) | None, "capture": …}; None: the image's
    join_policy: dict
    settings: dict
    settings_by_language: dict = field(default_factory=dict)   # what one language has of its own
    problems: list = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        """Names exactly this code and these values under this name: what autostop counts launches by."""
        what = {"name": self.name, "join_policy": self.join_policy, "settings": self.settings,
                **({"settings_by_language": self.settings_by_language} if self.settings_by_language else {}),
                **{k: self.code[k][1]["sha256"] if self.code[k] else IMAGE for k in KINDS}}
        return hashlib.sha256(json.dumps(what, sort_keys=True).encode()).hexdigest()[:16]

    @property
    def content(self) -> str:
        """The run's code and values without its name: the SHA-256 of the canonical JSON of its bundles and values. Two
        variants that differ only in name or match have the same content. What the automatic stop holds, so that stopped
        content is not chosen again under another name."""
        return content_sha256({k: self.code[k][1]["sha256"] if self.code[k] else IMAGE for k in KINDS},
                              self.join_policy, self.settings, self.settings_by_language)

    @property
    def is_image(self) -> bool:
        return not (self.join_policy or self.settings or self.settings_by_language or any(self.code.values()))


@dataclass
class Choice:
    run: Run
    reason: str                      # test_room | user | workspace | everyone | default | off | too_large | stops_unknown
    rollout_rev: int
    stopped: dict = field(default_factory=dict)   # variants this launch would have had, and why their content is stopped
    launched: int = field(default_factory=lambda: int(time.time()))
    rollout_sha256: Optional[str] = None          # of the rollout's signed bytes: another one under this revision is refused

    def used(self) -> dict:
        """The rollout this launch was made by, for ``meetings.data.bot_hot_used``."""
        return {"rev": self.rollout_rev, "sha256": self.rollout_sha256}

    def record(self) -> dict:
        """``meetings.data.bot_hot``."""
        r = self.run
        return {
            "variant": r.name, "reason": self.reason, "rollout_rev": self.rollout_rev,
            "fingerprint": r.fingerprint, "content": r.content, "launched": self.launched,
            **{k: ({"version": r.code[k][0], "sha256": r.code[k][1]["sha256"]} if r.code[k] else {"version": IMAGE})
               for k in KINDS},
            "join_policy": r.join_policy, "settings": r.settings,
            **({"settings_by_language": r.settings_by_language} if r.settings_by_language else {}),
            **({"problems": [_text(p, 300) for p in r.problems[:20]]} if r.problems else {}),
            **({"stopped": self.stopped} if self.stopped else {}),
        }


def newer_used(before: Any, given: dict) -> dict:
    """``meetings.data.bot_hot_used`` after one more launch: the newer of the meeting's own and the launch's. The writers of a
    meeting's row call it on the row they hold locked (``bot_spawn.ports.merge_data``), so a meeting-api still on revision 8
    never writes over another's 10, also when both launch the same room at once."""
    if isinstance(before, dict) and _is_int(before.get("rev")) and (
            before["rev"] > given["rev"] or before["rev"] == given["rev"] and before.get("sha256")):
        return before
    return given


# the bot's own image and values: no configuration is sent
IMAGE_RUN = Run(IMAGE, {k: None for k in KINDS}, {}, {})


def resolve(doc: dict, variant: Optional[dict]) -> Run:
    default = doc.get("default") or {}
    src = {**default, **{k: v for k, v in (variant or {}).items() if v is not None}}
    problems: list[str] = []
    code: dict = {}
    for kind in KINDS:
        version = src.get(kind) or IMAGE
        artifact = (doc.get("artifacts") or {}).get(version) if version != IMAGE else None
        if version != IMAGE and (not artifact or artifact.get("kind") != kind):
            problems.append(f"{kind} {version}: not a {kind} artifact of the rollout; the image's runs")
            artifact = None
        code[kind] = (version, artifact) if artifact else None
    policy, p1 = normalize(src.get("join_policy"), BOUNDS, "join_policy")
    settings, p2 = normalize(src.get("settings"), SETTING_BOUNDS, "settings")
    by_language, p3 = normalize_by_language(src.get("settings_by_language"), "settings_by_language")
    return Run(variant["name"] if variant else "default", code, policy, settings, by_language, problems + p1 + p2 + p3)


def _bucket(name: str, user_id: int, platform: str, native_meeting_id: str) -> int:
    h = hashlib.sha256(f"{name}|{user_id}|{platform}|{native_meeting_id}".encode()).digest()
    return int.from_bytes(h[:4], "big") % 100


def _match(variant: dict, doc: dict, *, user_id: int, platform: str, native_meeting_id: str,
           workspace_id: Optional[str]) -> Optional[str]:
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


def choose(doc: dict, *, user_id: int, platform: str, native_meeting_id: str,
           workspace_id: Optional[str] = None, stopped: Optional[dict] = None) -> Choice:
    """The launch's choice. ``stopped`` is autostop's verdict, ``{content: why}`` (``Run.content``): a variant whose
    content is stopped is passed over, under whatever name, and a stopped default runs the image."""
    stopped = stopped or {}
    passed: dict = {}
    for v in doc.get("variants") or []:
        why = _match(v, doc, user_id=user_id, platform=platform, native_meeting_id=native_meeting_id,
                     workspace_id=workspace_id)
        if not why or _bucket(v["name"], user_id, platform, native_meeting_id) >= v["percent"]:
            continue
        run = resolve(doc, v)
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
    """What a bot that is starting runs now: the run recorded at its spawn (``meetings.data.bot_hot``) as the rollout in force
    resolves it, never chosen again. ``stopped`` is autostop's verdict for this launch's account, ``{content: why}``; None
    when it is not known. The recorded variant runs only when the rollout still holds it with the same code and values
    (its fingerprint) and it is not stopped; else the default, and the image when the default is stopped too. No rollout, one
    that says ``off``, or an unknown verdict: the image. Returns the run and whether it is the one recorded."""
    recorded = recorded if isinstance(recorded, dict) else {}
    fingerprint = recorded.get("fingerprint")
    if not doc or doc.get("off") or stopped is None:
        run = IMAGE_RUN
    else:
        name = recorded.get("variant")
        variant = next((v for v in doc.get("variants") or [] if v.get("name") == name), None)
        run = resolve(doc, variant) if variant is not None or name == "default" else None
        if run is None or run.fingerprint != fingerprint or run.content in stopped:
            run = resolve(doc, None)
            if run.content in stopped:
                run = IMAGE_RUN
    same = run.fingerprint == fingerprint or (run.is_image and recorded.get("variant") in (None, IMAGE))
    return run, same


def launch_document(choice: Choice, link) -> dict:
    """bot-hot.v1 ``Launch``: what goes in ``VEXA_BOT_HOT_CONFIG``."""
    r = choice.run
    doc: dict = {"schema": "bot-hot.v1"}
    if r.join_policy:
        doc["joinPolicy"] = r.join_policy
    if r.settings:
        doc["settings"] = r.settings
    if r.settings_by_language:
        doc["settingsByLanguage"] = r.settings_by_language
    for kind in KINDS:
        if r.code[kind]:
            version, a = r.code[kind]
            doc[kind] = {"version": version, "sha256": a["sha256"], "url": link(a["key"]),
                         "signature": a["signature"], "keyId": a["key_id"], "api": a["api"]}
    return doc


# ── what the bot reports back ──────────────────────────────────────────────────────────────────

def _text(v: Any, most: int) -> str:
    """What Postgres can store: no NUL and no half of a surrogate pair."""
    return str(v)[:most].replace("\x00", "").encode("utf-8", "replace").decode()


def _scalar(v: Any) -> Any:
    if isinstance(v, str):
        return _text(v, 500)
    if isinstance(v, bool) or (isinstance(v, int) and abs(v) < 2**53) or (isinstance(v, float) and math.isfinite(v)):
        return v
    return None


def _bundle_report(raw: Any) -> Optional[dict]:
    if not isinstance(raw, dict) or raw.get("source") not in ("bundle", IMAGE):
        return None
    out = {k: _scalar(raw[k]) for k in ("source", "version", "sha256", "key_id", "fallback", "fallback_detail", "load_ms")
           if _scalar(raw.get(k)) is not None}
    asked = raw.get("requested")
    if isinstance(asked, dict):
        out["requested"] = {k: _text(asked[k], 200) for k in ("version", "sha256") if k in asked}
    return out


def sanitize_report(raw: Any) -> Optional[dict]:
    """The bot's ``bot_hot`` report (bot-hot.v1 ``Report``) reduced to what the contract names. Anything
    else is no report: None, and never a reason to change the transition it rides on."""
    if not isinstance(raw, dict) or not isinstance(raw.get("settings"), dict):
        return None
    problems = raw.get("problems")
    out: dict = {"settings": normalize(raw["settings"], SETTING_BOUNDS, "settings")[0],
                 "problems": [_text(p, 300) for p in problems[:20]] if isinstance(problems, list) else []}
    by_language = normalize_by_language(raw.get("settings_by_language"), "settings_by_language")[0]
    if by_language:
        out["settings_by_language"] = by_language
    for kind in KINDS:
        report = _bundle_report(raw.get(kind))
        if report:
            out[kind] = report
    if raw.get("confirm") in CONFIRMS:
        out["confirm"] = raw["confirm"]
    for k in AUDIO:                                  # when audio first flowed after the join, in ms (hot-report.ts)
        if _is_int(raw.get(k)) and 0 <= raw[k] < 2**53:
            out[k] = raw[k]
    if raw.get("audio_signal") is True:              # this bot reports the first audio as it comes (autostop.py)
        out["audio_signal"] = True
    return out


from vexa_meeting_api.bots.hot.store import HotBots, at_boot, default_hot_bots  # noqa: E402 — the store imports the choice above

__all__ = ["BOUNDS", "Choice", "ENV_VAR", "HotBots", "IMAGE", "IMAGE_RUN", "Run", "SETTING_BOUNDS", "at_boot", "choose",
           "default_hot_bots", "launch_document", "normalize", "resolve", "sanitize_report"]
