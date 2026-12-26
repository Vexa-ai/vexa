"""The list of trusted bundle keys that an operator gives the meeting bots.

A bot runs a downloaded bundle only when a key in its image's `keys.json` signed it, and the published image
holds no key. An operator puts a list of their own in a ConfigMap and names it here; it is then mounted over
that file. The name is the runtime's own setting: a launch request can neither set it nor see it.

A bot has to start without the list too. An optional mount does not give that: for a missing ConfigMap the
kubelet mounts a directory over the file, and the container does not start. So the ConfigMap is read before
each start, and a bot gets the mount only when the list is there.
"""
from __future__ import annotations

import json
import re
from typing import Mapping, Optional

BOT_KEYS_ENV = "RUNTIME_K8S_BOT_KEYS_CONFIGMAP"
BOT_KEYS_FILE = "/app/meetings/bot/hot/keys.json"
_VOLUME = "vexa-bot-keys"
_OBJECT_NAME = re.compile(r"[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?")


def config_map_name(env: Mapping[str, str]) -> Optional[str]:
    """The ConfigMap the operator names, or None. A value that is no object name raises ValueError."""
    name = (env.get(BOT_KEYS_ENV) or "").strip()
    if name and not _OBJECT_NAME.fullmatch(name):
        raise ValueError(f"{BOT_KEYS_ENV} is not a Kubernetes object name")
    return name or None


def list_key(status: int, config_map: dict) -> str:
    """The ConfigMap key that holds the list, from the API server's answer. ValueError says why there is none."""
    if status == 404:
        raise ValueError("it does not exist")
    if status != 200:
        raise ValueError(f"the API server answered {status}")
    data = config_map.get("data") or {}
    if len(data) != 1:
        raise ValueError(f"it must hold one file, it holds {len(data)}")
    ((key, text),) = data.items()
    try:
        document = json.loads(text)
    except ValueError:
        document = None
    if not isinstance(document, dict):
        raise ValueError(f"{key} is not a JSON object")
    return key


def mount(pod: dict, config_map: str, key: str) -> None:
    """Mount the list read-only over the image's own file."""
    spec = pod["spec"]
    spec.setdefault("volumes", []).append(
        {"name": _VOLUME, "configMap": {"name": config_map, "defaultMode": 0o444,
                                        "items": [{"key": key, "path": "keys.json"}]}})
    spec["containers"][0].setdefault("volumeMounts", []).append(
        {"name": _VOLUME, "mountPath": BOT_KEYS_FILE, "subPath": "keys.json", "readOnly": True})
