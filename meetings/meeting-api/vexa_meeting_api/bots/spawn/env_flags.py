"""The boolean flags of a bot spawn: a request's own value over the deployment's, and the deployment's
capture-signal default. How a flag is read from the environment is ``machinery/infra/env_flags.py``.
"""

import os
from typing import Optional

from vexa_meeting_api.machinery.infra.env_flags import FALSE_WORDS, TRUE_WORDS, env_flag


class InvalidFlagValue(ValueError):
    """A caller-supplied flag value that is neither a bool nor a recognized boolean string."""

    def __init__(self, field: str):
        super().__init__(f"{field} must be a boolean")
        self.field = field


def resolve_spawn_flag(
    env_name: str,
    value: Optional[object] = None,
    *,
    default: bool = True,
    field: Optional[str] = None,
) -> bool:
    """THE single resolution for a spawn boolean, shared by every caller of ``request_bot``.

    An explicit caller value wins; otherwise the env decides (through ``env_flag``, so a
    set-but-empty value keeps the default rather than inverting it). The caller value is
    type-validated — a bool is honored, a recognized string is parsed, an empty string is an
    explicit False (a request body that says ``""`` asked for off), and anything else raises
    ``InvalidFlagValue`` rather than being ``bool()``-coerced (which turned ``"false"`` into True).

    It lives HERE, not in ``router.py``, because the HTTP route is not the only spawner: the
    auto-join sweep spawns the same bots and must resolve the same way. When the sweep read no
    default at all it inherited ``request_bot``'s ``recording_enabled=False`` and every
    calendar-joined bot silently skipped recording while every manual bot recorded (#1216, proven
    on one deployment by one auto-joined and one manual meeting). One resolver is what makes that drift impossible.
    """
    if value is None:
        return env_flag(env_name, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        v = value.strip().lower()
        if v in TRUE_WORDS:
            return True
        if v in FALSE_WORDS or v == "":
            return False
    raise InvalidFlagValue(field or env_name.lower())


#: The deployment's own answer to "does a bot tape its captured signal when nobody has said?".
#: admin-api reads the same key for its last tier (user > platform setting > THIS), and meeting-api
#: reads it only when identity gave no answer at all. The Helm chart sets it to ``false``.
CAPTURE_SIGNAL_DEFAULT_ENV = "VEXA_CAPTURE_SIGNAL_DEFAULT"
#: The version of the operator's terms an account must have accepted to be taped. Only identity knows who did.
CAPTURE_SIGNAL_TERMS_ENV = "VEXA_CAPTURE_SIGNAL_TERMS"


#: The sentence that tells a meeting about its tape. While it is set, only a meeting that hears it is taped.
CAPTURE_SIGNAL_NOTICE_ENV = "VEXA_CAPTURE_SIGNAL_NOTICE"
#: The longest notice the sentence is added to, sentence included. The platforms publish no limit for a line of the
#: meeting chat, and a bot that has to post its notice first leaves when the chat refuses it, so this stays short.
TAPE_NOTICE_MAX_CHARS = 500


def notice_with_tape(notice: Optional[str], *, notice_first: bool, recorded: bool) -> Optional[str]:
    """The chat notice of a meeting that may be taped, or ``None`` where it may not be.

    Without ``VEXA_CAPTURE_SIGNAL_NOTICE`` the notice is returned as it came, and ``""`` stands for none. With it, a
    meeting is taped only when it is recorded and its notice is posted before anything is heard, and the sentence is
    added to that notice. Where both together pass ``TAPE_NOTICE_MAX_CHARS`` there is no tape, and the notice goes out as it came."""
    sentence = (os.getenv(CAPTURE_SIGNAL_NOTICE_ENV) or "").strip()
    if not sentence:
        return notice or ""
    if not (notice and notice_first and recorded):
        return None
    told = f"{notice.rstrip()} {sentence}"
    return told if len(told) <= TAPE_NOTICE_MAX_CHARS else None


class InvalidDeploymentFlag(ValueError):
    """A deployment flag whose value is not a recognized boolean. Raised, never guessed: a typo in
    a data-protection switch must stop the boot, not quietly read as the default."""


def capture_signal_unanswered() -> bool:
    """Whether a bot tapes when identity gave no answer: the deployment's default, and never while a tape needs
    accepted terms."""
    return capture_signal_default() and not (os.getenv(CAPTURE_SIGNAL_TERMS_ENV) or "").strip()


def capture_signal_default(raw: Optional[str] = None) -> bool:
    """``VEXA_CAPTURE_SIGNAL_DEFAULT`` as a boolean: unset or empty is ``True`` (the compose and
    Lite default, unchanged), a recognized value is honoured, anything else raises
    ``InvalidDeploymentFlag``. ``raw`` is the test seam; production reads the environment.

    Strict where ``env_flag`` is lenient on purpose: ``env_flag`` keeps the default on a typo
    because its default is the product working; this switch's safe side depends on the deployment,
    so no side may be chosen for the operator. The boot calls this once (``__main__``)."""
    value = os.getenv(CAPTURE_SIGNAL_DEFAULT_ENV) if raw is None else raw
    if value is None or not value.strip():
        return True
    v = value.strip().lower()
    if v in TRUE_WORDS:
        return True
    if v in FALSE_WORDS:
        return False
    raise InvalidDeploymentFlag(
        f"{CAPTURE_SIGNAL_DEFAULT_ENV}={value!r} is not a recognized boolean "
        f"({'/'.join(TRUE_WORDS)} / {'/'.join(FALSE_WORDS)})")
