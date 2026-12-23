"""Whether a bot records its capture signal: the raw stream kept for replaying a meeting offline."""
import os
from typing import Optional

#: The deployment's default for the captured-signal tape, the last tier below. meeting-api reads
#: the same key for the case where it gets no answer from here. The Helm chart sets it to false.
CAPTURE_SIGNAL_DEFAULT_ENV = "VEXA_CAPTURE_SIGNAL_DEFAULT"
_FLAG_FALSE = ("false", "0", "no", "off")
_FLAG_TRUE = ("true", "1", "yes", "on")


def resolve_capture_signal(user_data: dict, platform_diagnostics: dict,
                            deployment_default: Optional[bool] = None) -> bool:
    """Whether this user's bots tee the captured-signal tape: user > platform_settings > the
    deployment default (``VEXA_CAPTURE_SIGNAL_DEFAULT``; unset = ON).

    ON where nothing is configured is the product decision for compose and Lite: prod meetings are
    the fixture source. The Helm chart ships the deployment default OFF, so an enterprise install
    tapes nothing unless an operator turns it on. The flags exist to change collection fleet-wide
    with no redeploy (``PUT /internal/settings/diagnostics {"capture_signal": "false"}``), and
    per-user (``users.data["diagnostics"]["capture_signal"]``) for one account.
    ``deployment_default`` is the test seam; ``None`` reads the environment.
    """
    for source in (user_data.get("diagnostics") or {}, platform_diagnostics or {}):
        flag = _as_flag(source.get("capture_signal") if isinstance(source, dict) else None)
        if flag is not None:
            return flag
    return capture_signal_default() if deployment_default is None else deployment_default


def capture_signal_default(raw: Optional[str] = None) -> bool:
    """``VEXA_CAPTURE_SIGNAL_DEFAULT`` as a boolean: unset or empty is ``True`` (compose and Lite,
    unchanged); a recognized value is honoured; anything else raises ``ValueError``, which the boot
    turns into a refusal (``__main__``). ``raw`` is the test seam."""
    value = os.getenv(CAPTURE_SIGNAL_DEFAULT_ENV) if raw is None else raw
    if value is None or not value.strip():
        return True
    flag = _as_flag(value)
    if flag is None:
        raise ValueError(f"{CAPTURE_SIGNAL_DEFAULT_ENV}={value!r} is not a recognized boolean "
                         f"({'/'.join(_FLAG_TRUE)} / {'/'.join(_FLAG_FALSE)})")
    return flag


def _as_flag(value) -> Optional[bool]:
    """TRI-STATE read of a stored boolean-ish setting: ``True``/``False`` when the field carries a
    recognized value, ``None`` when it is absent, empty, or unrecognized.

    Tri-state is load-bearing here, unlike ``resolve_effective``'s truthiness fold: a stored
    ``"false"`` is exactly what a kill switch is FOR, and ``if value:`` would discard it and fall
    through to the next tier. An unrecognized value resolves to ``None`` (fall through) rather than
    to a guess — same discipline as meeting-api's ``env_flag``: a typo is not an explicit opt-out.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        v = value.strip().lower()
        if v in _FLAG_TRUE:
            return True
        if v in _FLAG_FALSE:
            return False
    return None
