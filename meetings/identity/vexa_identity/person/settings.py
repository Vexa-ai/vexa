"""PERSON FACTS — the settings identity owns, and the only place they live.

WHY IDENTITY. These keys are facts about a PERSON: which clock their times are stated in, and
how they want to be contacted. They lived in `.settings.json`, a file in a workspace in the AGENT
domain, written by the control MCP and read by flows. That made two domains depend on a third for a
fact about a person — so a deployment without the agent domain had people with no timezone and no
mail preferences, and flows could neither state a time in their clock nor honour "stop mailing me
minutes". Identity is the only domain everyone may depend on (a product decision), and this
is the kind of fact that belongs to it.

WHAT IS NOT HERE, DELIBERATELY. `bot_name`. A bot default is a fact about the BOT, and the bot is
the meetings domain's — it already resolves one through `/internal/users/{id}/bot-context`. Adding
it to this vocabulary would make a fourth store for one fact.

THE VOCABULARY IS CLOSED and an unknown key is refused WITH the list. A setting that silently does
nothing is worse than an error, and an agent with no vocabulary invents one.

THE DOORS (`settings_doors.py`). This module is pure; every one of its functions is reached through
exactly one route, and for one release NONE of the writers had one — the read door shipped alone,
so identity could only ever answer DEFAULTS and everybody who had turned their minutes off, or who
lives outside UTC, silently reverted on upgrade. That is the failure this file was written to end,
caused by the file being wired up halfway.

  * ``GET  /internal/users/{id}/settings`` → `read_person_facts` — what flows reads before it mails
    somebody or states a time. The PERSON facts; `bot_name` is not among them.
  * ``PUT  /internal/users/{id}/settings`` → `apply` — the write half, partial and validated
    all-or-nothing. Body: any subset of ``timezone``, ``mail_minutes``, ``mail_join``,
    ``mail_rsvp``, ``mail_prep``, ``guest_prelobby_failure``, ``presence``, ``in_person``. `bot_name` is REFUSED there (422): it is a fact about the bot,
    meetings owns it, and it already has a door.
  * ``GET  /internal/presence?ids=1,2`` → `presence_choice` — agent-api's batch read of the
    `presence` choice for the members of one desktop; ``null`` is "never chosen".
  * ``POST /admin/users/{id}/settings/import`` → `plan_import` — the operator-driven one-shot
    migration. Body is the old ``.settings.json`` object verbatim, `bot_name` included; this is the
    one path that carries that key, into the bot's own store, and only when that store is empty.

Both internal doors require ``INTERNAL_API_SECRET``: the person is named in
the path by the caller, so an unauthenticated answer is a cross-user read of private preferences.
"""
from __future__ import annotations

from typing import Any, Dict, Tuple

from vexa_identity.person.default_bot_name import default_bot_name

DATA_KEY = "person_settings"

#: key -> (default, kind, what it means to the person)
VOCAB: Dict[str, Tuple[Any, str, str]] = {
    "timezone":     ("", "text",
                     "their IANA zone, e.g. Europe/Lisbon — every time is stated in it"),
    "mail_minutes": (True, "on/off",
                     "the write-up after a meeting ends"),
    "mail_join":    (False, "on/off",
                     "a note each time the notetaker joins a call"),
    "mail_rsvp":    (True, "on/off",
                     "replying yes in the calendar when Vexa is invited to a meeting"),
    "mail_prep":    (True, "on/off",
                     "the day-before prepare email for upcoming meetings"),
    # Whether colleagues see a coarse "active now / today" dot for them. Changed by the person
    # with their own credential only (`settings_doors`), never by a worker acting for them.
    # `guest_prelobby_failure`: what follows a GUEST Meet bot that
    # fails before the lobby. "" = follow the organisation (platform setting `meet_join`), whose own
    # default is retry_signed_in. Resolved for the bot in /internal/users/{id}/bot-context.
    "guest_prelobby_failure": ("", "choice",
                     "when a guest Meet bot cannot get in before the lobby: retry_signed_in (a company "
                     "bot account, at once), guest_retry, or fail; empty follows the organisation"),
    "presence":     (True, "on/off",
                     "whether colleagues see that they were active (now / today, never a time) in "
                     "a chat or workspace they share"),
    # Recording a talk in a room with a phone (a beta). The value names the confirmation text the
    # person agreed to; a newer text is a new value. Both texts are taken: the dashboard offers only the
    # newest, and the voices side tells voices apart only for in-person.v1.
    "in_person":    ("", "choice",
                     "recording a room with a phone: in-person.v2 (they confirmed that everyone in the room is "
                     "told that Vexa writes down what is said and agrees, and that it is not for rooms in "
                     "Illinois, Texas or Colorado), in-person.v1 (the same, and that the voices are told apart "
                     "after), or empty for off"),
}

#: Settings only the person changes, with their own credential — a worker acting for them, even
#: with the person in the loop, may read them and may not change them.
PERSON_ONLY = frozenset({"presence", "in_person"})

#: The bot default. `coerce` knows it so the IMPORT door can carry it out of the old file; the
#: person-settings write door refuses it (see the module docstring). Stored in the ONE place
#: meetings already reads.
BOT_NAME_KEY = "bot_name"
BOT_NAME_STORE = "calendar_bot_name"
BOT_NAME_MEANING = "the name the notetaker shows up as in the room"

#: The settings a person-settings door accepts, with what each means: every refusal lists these.
PERSON_MEANINGS = {k: v[2] for k, v in VOCAB.items()}
MEANINGS = {**PERSON_MEANINGS, BOT_NAME_KEY: BOT_NAME_MEANING}
DEFAULTS = {k: v[0] for k, v in VOCAB.items()}

#: The values a "choice" setting takes ("" = unset: the next tier decides).
CHOICES: Dict[str, Tuple[str, ...]] = {
    "guest_prelobby_failure": ("retry_signed_in", "guest_retry", "fail"),
    "in_person": ("in-person.v1", "in-person.v2"),
}

_TRUE = ("on", "true", "yes", "1")
_FALSE = ("off", "false", "no", "0")


class Refused(ValueError):
    """An unknown key, or a value the vocabulary does not accept. ``detail`` is safe to return."""

    def __init__(self, detail: dict) -> None:
        super().__init__(str(detail))
        self.detail = detail


def presence_choice(data: dict | None) -> "bool | None":
    """The person's own presence choice, or ``None`` when they never made one. The ONE place
    "never chosen" is told from "chose to be seen": agent-api needs it once, to carry an opt-out
    recorded before this setting existed over without overriding a later choice."""
    raw = (data or {}).get(DATA_KEY)
    value = raw.get("presence") if isinstance(raw, dict) else None
    return value if isinstance(value, bool) else None


def read_person_facts(data: dict | None) -> dict:
    """The PERSON facts, and only those — what flows reads over the internal edge.

    `bot_name` is excluded deliberately: it is a fact about the bot, meetings resolves it on the
    spawn path, and serving it here would invite exactly the second reader this move removed."""
    out = read(data)
    out.pop(BOT_NAME_KEY, None)
    # A fact about the BOT too (`guest_prelobby_failure`): meetings reads it through bot-context.
    out.pop("guest_prelobby_failure", None)
    return out


def read(data: dict | None) -> dict:
    """This person's settings, defaults filled in. Never raises, never empty, never a missing key.

    A caller that has to tell "unset" from "off" will get it wrong eventually, and the wrong way
    round is a person who quietly stops receiving their minutes."""
    data = data or {}
    raw = data.get(DATA_KEY) or {}
    out = dict(DEFAULTS)
    if isinstance(raw, dict):
        out.update({k: v for k, v in raw.items() if k in VOCAB})
    # From the ONE store, not from a copy of it here.
    out[BOT_NAME_KEY] = data.get(BOT_NAME_STORE) or default_bot_name()
    return out


def coerce(key: str, value: Any) -> Any:  # noqa: C901
    """One value, validated in the domain that owns it — so there is ONE parser, not one per caller.

    The MCP tool passes through whatever the person said ("off", "no", "yes"), because deciding what
    those words mean is this vocabulary's job and not the tool's."""
    if key == BOT_NAME_KEY:
        name = str(value).strip()
        if not name:
            raise Refused({"refused": "bot_name cannot be empty",
                           "give_me": "the name the notetaker should show up as"})
        return name[:64]
    if key not in VOCAB:
        raise Refused({
            "refused": f"there is no setting called {key!r}",
            "the_settings_that_exist": PERSON_MEANINGS,
            "do": ("pick one of these, or report it as a rough edge if the thing they want is "
                   "missing — do NOT edit a flow to work around it."),
        })
    _default, kind, _meaning = VOCAB[key]
    if kind == "on/off":
        if isinstance(value, bool):
            return value
        v = str(value).strip().lower()
        if v not in _TRUE + _FALSE:
            raise Refused({"refused": f"{key} is on or off", "you_sent": value})
        return v in _TRUE
    if kind == "choice":
        v = str(value if value is not None else "").strip().lower()
        if v and v not in CHOICES[key]:
            raise Refused({"refused": f"{key} is one of {list(CHOICES[key])} (or empty)", "you_sent": value})
        return v
    val = str(value).strip()
    if key == "timezone" and val:
        try:
            import zoneinfo
            zoneinfo.ZoneInfo(val)
        except Exception:  # noqa: BLE001
            raise Refused({"refused": f"{val!r} is not a timezone",
                           "give_me": "an IANA name like Europe/Lisbon"})
    return val


def apply(data: dict | None, update: dict) -> dict:
    """The new ``users.data`` for this person. Validates EVERY key before writing ANY of them: a
    half-applied settings change is a person who thinks they turned two things off and turned one."""
    if not isinstance(update, dict) or not update:
        raise Refused({"refused": "give at least one setting to change",
                       "the_settings_that_exist": PERSON_MEANINGS})
    cleaned = {k: coerce(k, v) for k, v in update.items()}
    out = dict(data or {})
    # THE BOT FACT GOES TO THE BOT'S STORE. Same key meetings already reads, so a person who sets a
    # name here and a person who sets one on the calendar screen are setting one thing.
    if BOT_NAME_KEY in cleaned:
        out[BOT_NAME_STORE] = cleaned.pop(BOT_NAME_KEY)
    stored = dict(out.get(DATA_KEY) or {})
    stored.update(cleaned)
    out[DATA_KEY] = stored
    return out


def plan_import(existing: dict | None, legacy: dict | None) -> tuple:
    """The one-shot migration off `.settings.json`, as a pure decision. Returns
    ``(new_data, imported, kept, dropped)``.

    THREE RULES, and each is a failure this migration could otherwise cause:

      * a key the person has ALREADY set through the new door is KEPT, never overwritten. The
        migration is re-runnable across an estate where somebody has since changed a preference,
        and a second run that clobbered it would silently undo a person's choice.
      * `bot_name` is IMPORTED INTO THE BOT'S OWN STORE (`calendar_bot_name`), and only when that
        store is empty — so nobody's bot changes the name it shows up as, in either direction: a
        person who set one on the calendar screen keeps it, and a person who only ever set one in
        chat keeps THAT. This is the whole reason the migration exists rather than a delete.
      * an unknown key is DROPPED, not refused. A migration that stops on one odd key leaves half
        the estate on the old store, and there is no second run that fixes that.
    """
    out = dict(existing or {})
    stored = dict(out.get(DATA_KEY) or {})
    imported: Dict[str, Any] = {}
    kept, dropped = [], []
    for key, value in (legacy or {}).items():
        if key == BOT_NAME_KEY:
            if out.get(BOT_NAME_STORE):
                kept.append(key)
            else:
                try:
                    out[BOT_NAME_STORE] = coerce(key, value)
                    imported[key] = out[BOT_NAME_STORE]
                except Refused:
                    dropped.append(key)
            continue
        if key not in VOCAB:
            dropped.append(key)
            continue
        if key in stored:
            kept.append(key)
            continue
        try:
            imported[key] = coerce(key, value)
        except Refused:
            dropped.append(key)
    stored.update({k: v for k, v in imported.items() if k in VOCAB})
    out[DATA_KEY] = stored
    return out, imported, sorted(kept), sorted(dropped)
