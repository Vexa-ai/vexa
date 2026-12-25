"""The documented command that makes the broker's keys Secret by hand makes every key the chart mounts,
and the documented store-key rotation leaves no store that keeps the broker not ready."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CHART_SECRET = ROOT / "meetings/shared/deploy/helm/charts/vexa/templates/secret-credential-broker.yaml"
DOCS = ROOT / "shared/docs/docs/connections.mdx"
COMPOSE = ROOT / "meetings/shared/deploy/compose/docker-compose.yml"


def _chart_keys() -> set[str]:
    listed = re.search(r'range \$key := list ((?:"[^"]+"\s*)+)', CHART_SECRET.read_text())
    assert listed, "the chart's Secret no longer lists its keys in one range"
    return set(re.findall(r'"([^"]+)"', listed.group(1)))


def test_the_documented_secret_command_makes_every_key_the_chart_mounts():
    command = re.search(r"kubectl create secret generic vexa-connections-keys(.*?)```", DOCS.read_text(), re.S)
    assert command
    made = set(re.findall(r"--from-literal=([\w.]+)=", command.group(1)))
    assert _chart_keys() <= made


def test_rotating_the_store_key_in_compose_removes_the_store_with_it():
    note = re.search(r"To rotate a key.*?\n  [a-z]", COMPOSE.read_text(), re.S)
    assert note and "connections-state" in note.group(0)
