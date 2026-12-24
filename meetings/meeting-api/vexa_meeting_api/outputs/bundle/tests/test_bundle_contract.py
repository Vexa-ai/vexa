"""meeting-bundle.v1 conformance: the exporter and the importer are held to the SAME goldens the
Node validator re-derives (`meetings/shared/contracts/meeting-bundle.v1/validate.mjs`).

* every golden bundle is byte-for-byte what the shipped writer produces from its fixed inputs;
* the shipped exporter (`export_meeting`, over the stores) produces the transcript-only golden
  exactly, so the export route and the golden cannot drift;
* the shipped importer accepts every golden bundle and refuses every refused golden with the code
  `golden/refused/refused.json` names — the code the Node validator gives the same file.
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
from pathlib import Path
from datetime import datetime, timezone

import pytest

from doubles import bundle_goldens as G
from vexa_meeting_api.outputs.bundle import BundleRefused, deployment_id, export_meeting, read_bundle, read_parts
from vexa_meeting_api.outputs.bundle.archive.conform import conform
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.outputs.recordings import finalize_master
from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage
from doubles.places import PACKAGE

REGEN = os.environ.get("MEETING_BUNDLE_REGEN") == "1"


def _check_or_write(path, data: bytes):
    if REGEN:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    assert path.is_file(), f"missing golden {path} — regenerate with MEETING_BUNDLE_REGEN=1"
    assert path.read_bytes() == data, f"{path.name} differs from what the shipped code writes"


@pytest.mark.parametrize("name", G.GOOD)
def test_golden_bundle_is_what_the_writer_produces(name):
    _check_or_write(G.GOLDEN / "bundles" / f"{name}.zip", G.golden_bundle(name))


@pytest.mark.parametrize("name", sorted(G.REFUSED))
def test_refused_golden_is_what_the_fixture_builds(name):
    _check_or_write(G.GOLDEN / "refused" / f"{name}.zip", G.refused_bundle(name))


def test_refused_table_names_every_refused_golden():
    rows = [{"bundle": f"{n}.zip", "code": c, "why": w} for n, (c, w) in sorted(G.REFUSED.items())]
    _check_or_write(G.GOLDEN / "refused" / "refused.json",
                    (json.dumps(rows, indent=2) + "\n").encode())
    for row in rows:
        assert conform("RefusedVector", row) is None


def test_golden_parts_are_what_the_writer_produces():
    _check_or_write(G.GOLDEN / "parts" / "workspace-and-notes.zip", G.golden_parts())
    rows = [{"bundle": f"{n}.zip", "code": c, "why": w} for n, (c, w) in sorted(G.REFUSED_PARTS.items())]
    _check_or_write(G.GOLDEN / "parts" / "refused.json", (json.dumps(rows, indent=2) + "\n").encode())
    for name in G.REFUSED_PARTS:
        _check_or_write(G.GOLDEN / "parts" / f"{name}.zip", G.refused_bundle(name))


def test_the_parts_reader_accepts_the_golden_and_refuses_the_refused():
    workspace, notes = read_parts((G.GOLDEN / "parts" / "workspace-and-notes.zip").read_bytes())
    assert workspace == sorted(G.WORKSPACE) and notes == G.NOTES_PAGE
    for name, (code, _why) in G.REFUSED_PARTS.items():
        with pytest.raises(BundleRefused) as refused:
            read_parts((G.GOLDEN / "parts" / f"{name}.zip").read_bytes())
        assert refused.value.code == code, refused.value.detail


#: The parts of the contract's codec with no reader here, and `_schema`, which looks elsewhere for its file.
NOT_COMPARED = {"iso", "is_bundle_path", "KNOWN_ROLES", "schema"}


def _definitions(path) -> dict:
    """Each function, class and value of a file as its code: no docstrings, and a name that is private in
    the one file and shared in the other counts as one name."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            node.id = node.id.lstrip("_")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            node.name = node.name.lstrip("_")
            if ast.get_docstring(node) is not None:
                node.body = node.body[1:]
    found = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found[node.name] = ast.dump(node)
        elif isinstance(node, ast.Assign) and node.targets[0].id != "all__":
            found[node.targets[0].id] = ast.dump(node.value)
    return {name: code for name, code in found.items() if name not in NOT_COMPARED}


def test_the_schema_is_the_contracts_bytes():
    assert (PACKAGE / "outputs" / "bundle" / "meeting-bundle.schema.json").read_bytes() == \
        (G.CONTRACT_DIR / "meeting-bundle.schema.json").read_bytes()


def test_the_archive_is_the_contracts_codec():
    """The canonical codec lives in the contract as one file; here it stands as one idea per file. The code
    is the same, piece by piece, so neither can change without the other."""
    here = {}
    for path in (PACKAGE / "outputs" / "bundle" / "archive").glob("*.py"):
        here.update(_definitions(path))
    assert here == _definitions(G.CONTRACT_DIR / "bundle_codec.py")


def test_golden_deployment_id_is_the_derivation():
    with (G.GOLDEN / "bundles" / "transcript-only.zip").open("rb") as fh:
        manifest = read_bundle(fh.read()).manifest
    assert manifest["source"]["deployment_id"] == deployment_id(G.GOLDEN_SECRET)


@pytest.mark.parametrize("name", G.GOOD)
def test_importer_accepts_every_golden_bundle(name):
    parsed = read_bundle((G.GOLDEN / "bundles" / f"{name}.zip").read_bytes())
    assert [s["text"] for s in parsed.transcript["segments"]] == [s["text"] for s in G.SEGMENTS]
    assert len(parsed.media) == (1 if name == "with-audio" else 0)


@pytest.mark.parametrize("name", sorted(G.REFUSED))
def test_importer_refuses_every_refused_golden_with_its_code(name):
    with pytest.raises(BundleRefused) as refused:
        read_bundle((G.GOLDEN / "refused" / f"{name}.zip").read_bytes())
    assert refused.value.code == G.REFUSED[name][0], refused.value.detail


async def test_the_shipped_exporter_writes_the_golden_bytes():
    store = InMemoryTranscriptStore()
    m = G.meeting([])
    mid = store.seed_meeting(
        user_id=1, platform=m["platform"], native_meeting_id=m["native_meeting_id"], status="completed",
        meeting_id=G.SOURCE_MEETING_ID, start_time=m["start_time"], end_time=m["end_time"],
        data={"title": m["title"], "metadata": G.ANNOTATIONS["metadata"]},
        segments=[{**s, "segment_id": f"s-{i}"} for i, s in enumerate(G.SEGMENTS)],
    )
    archive, filename = await export_meeting(
        store, InMemoryRecordingRepo(), InMemoryStorage(), user_id=1, meeting_id=mid,
        secret=G.GOLDEN_SECRET, finalize=finalize_master,
        now=datetime(2026, 10, 10, 12, 0, tzinfo=timezone.utc), bundle_id=G.BUNDLE_ID)
    assert filename == "release-sync.meeting-bundle.zip"
    assert archive == (G.GOLDEN / "bundles" / "transcript-only.zip").read_bytes()


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not on PATH")
def test_node_validator_agrees():
    """The second-language half: the contract's own validator, run on the same goldens."""
    root = G.CONTRACT_DIR.parents[3]
    if not (root / "node_modules" / "ajv").exists():
        pytest.skip("repo node_modules not installed")
    out = subprocess.run(["node", str(G.CONTRACT_DIR / "validate.mjs"), "--check"],
                         capture_output=True, text=True, cwd=root)
    assert out.returncode == 0, out.stdout + out.stderr
