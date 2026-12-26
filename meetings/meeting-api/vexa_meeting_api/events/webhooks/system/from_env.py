"""The operator's targets, read from the environment once at boot."""
from __future__ import annotations

import json
import math
import os
from typing import Any

from vexa_meeting_api.events.webhooks.errors import SystemTargetsMisconfigured
from vexa_meeting_api.events.webhooks.http_transport import plain_transport
from vexa_meeting_api.events.webhooks.ports import Transport
from vexa_meeting_api.events.webhooks.system.sink import SystemWebhookFanout, SystemWebhookSink
from vexa_meeting_api.events.webhooks.system.targets import (
    DEFAULT_TARGET_NAME,
    TARGET_NAME_PATTERN,
    SystemTarget,
    is_target_name,
)
from vexa_meeting_api.machinery.infra.declared_settings import settings

# The default target: a pair, set together or not at all.
URL_ENV = "VEXA_SYSTEM_WEBHOOK_URL"
SECRET_ENV = "VEXA_SYSTEM_WEBHOOK_SECRET"
ALLOW_PRIVATE_HTTP_ENV = "VEXA_SYSTEM_WEBHOOK_ALLOW_PRIVATE_HTTP"
TIMEOUT_ENV = "VEXA_SYSTEM_WEBHOOK_TIMEOUT_S"  # default 10; above 0, at most 60
# Named targets: a JSON list of {name, url, allow_private_http?, timeout_s?} and a JSON object name -> secret.
TARGETS_ENV = "VEXA_SYSTEM_WEBHOOK_TARGETS"
TARGET_SECRETS_ENV = "VEXA_SYSTEM_WEBHOOK_TARGET_SECRETS"
TARGET_KEYS = frozenset({"name", "url", "allow_private_http", "timeout_s"})


def build_system_webhook_from_env(
    redis: Any,
    *,
    transport: Transport | None = None,
) -> SystemWebhookSink | SystemWebhookFanout | None:
    """None when nothing is configured; one sink for the default target alone; a fanout otherwise.

    In a fanout the default target, when configured, comes first. Each sink checks its own target's
    address when it is made (`targets.checked_target`).
    """
    targets = [*_default_target(), *_named_targets()]
    if not targets:
        return None
    default_timeout = _timeout(os.getenv(TIMEOUT_ENV, "10"), TIMEOUT_ENV)
    _refuse_a_shared_secret(targets)
    sinks = [
        SystemWebhookSink(
            name=target.name, url=target.url, secret=target.secret,
            allow_private_http=target.allow_private_http, redis=redis,
            transport=transport or plain_transport(target.timeout_s or default_timeout),
        )
        for target in targets
    ]
    only_default = [target.name for target in targets] == [DEFAULT_TARGET_NAME]
    return sinks[0] if only_default else SystemWebhookFanout(sinks)


def _timeout(value: Any, field: str) -> float:
    try:
        timeout = float(value)
    except (TypeError, ValueError):
        timeout = math.nan
    if isinstance(value, bool) or not 0 < timeout <= 60:
        raise SystemTargetsMisconfigured(f"{field} must be a finite number greater than 0 and at most 60")
    return timeout


def _default_target() -> list[SystemTarget]:
    """Zero or one target from the URL and secret pair; one without the other is refused."""
    url = (os.getenv(URL_ENV) or "").strip()
    secret = (os.getenv(SECRET_ENV) or "").strip()
    if bool(url) != bool(secret):
        raise SystemTargetsMisconfigured(f"{URL_ENV} and {SECRET_ENV} must be configured together")
    if not url:
        return []
    return [SystemTarget(name=DEFAULT_TARGET_NAME, url=url, secret=secret,
                         allow_private_http=settings.boolean(ALLOW_PRIVATE_HTTP_ENV, False))]


def _named_targets() -> list[SystemTarget]:
    """The targets list joined to its secrets. No refusal echoes a secret."""
    raw_targets = (os.getenv(TARGETS_ENV) or "").strip()
    raw_secrets = (os.getenv(TARGET_SECRETS_ENV) or "").strip()
    if not raw_targets and not raw_secrets:
        return []
    if not raw_targets or not raw_secrets:
        raise SystemTargetsMisconfigured(f"{TARGETS_ENV} and {TARGET_SECRETS_ENV} must be configured together")
    declared, secrets = _declared(raw_targets), _secrets(raw_secrets)
    fields = [_target_fields(target) for target in declared]
    names = [target["name"] for target in fields]
    if len(set(names)) != len(names):
        raise SystemTargetsMisconfigured("system webhook target names must be unique")
    if set(secrets) != set(names):
        raise SystemTargetsMisconfigured(f"{TARGET_SECRETS_ENV} must name exactly the targets in {TARGETS_ENV}")
    return [SystemTarget(**target, secret=secrets[target["name"]].strip()) for target in fields]


def _declared(raw: str) -> list:
    try:
        targets = json.loads(raw)
    except ValueError as exc:
        raise SystemTargetsMisconfigured(f"{TARGETS_ENV} must be a JSON list of targets") from exc
    if not isinstance(targets, list) or not targets:
        raise SystemTargetsMisconfigured(f"{TARGETS_ENV} must be a non-empty JSON list")
    return targets


def _secrets(raw: str) -> dict:
    try:
        secrets = json.loads(raw)
    except ValueError:
        # `from None`: the decoder's message quotes the input, which is secret.
        raise SystemTargetsMisconfigured(
            f"{TARGET_SECRETS_ENV} must be a JSON object of target name to secret") from None
    if not isinstance(secrets, dict) or not all(
        isinstance(value, str) and value.strip() for value in secrets.values()
    ):
        raise SystemTargetsMisconfigured(f"{TARGET_SECRETS_ENV} must map each target name to a non-empty secret")
    return secrets


def _target_fields(target: Any) -> dict:
    """One declared target, its fields known and of the right type."""
    if not isinstance(target, dict):
        raise SystemTargetsMisconfigured("each system webhook target must be an object")
    unknown = set(target) - TARGET_KEYS
    if unknown:
        raise SystemTargetsMisconfigured("system webhook target has unknown field(s): " + ",".join(sorted(unknown)))
    name = target.get("name")
    if not isinstance(name, str) or not is_target_name(name):
        raise SystemTargetsMisconfigured(f"system webhook target name must match {TARGET_NAME_PATTERN}")
    if name == DEFAULT_TARGET_NAME:
        raise SystemTargetsMisconfigured(
            f"system webhook target name '{DEFAULT_TARGET_NAME}' is reserved for {URL_ENV}")
    url = target.get("url")
    if not isinstance(url, str) or not url.strip():
        raise SystemTargetsMisconfigured(f"system webhook target {name} needs a url")
    allow_private_http = target.get("allow_private_http", False)
    if not isinstance(allow_private_http, bool):
        raise SystemTargetsMisconfigured(f"system webhook target {name} allow_private_http must be boolean")
    timeout = target.get("timeout_s")
    return {
        "name": name, "url": url, "allow_private_http": allow_private_http,
        "timeout_s": None if timeout is None else _timeout(timeout, f"system webhook target {name} timeout_s"),
    }


def _refuse_a_shared_secret(targets: list[SystemTarget]) -> None:
    seen: set[str] = set()
    for target in targets:
        if target.secret in seen:
            raise SystemTargetsMisconfigured(
                f"system webhook target {target.name} must have its own secret, not one shared with another target")
        seen.add(target.secret)
