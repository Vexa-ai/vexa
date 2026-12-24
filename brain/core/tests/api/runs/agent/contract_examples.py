"""A contract of the agent's two seams, as its tests read it: the schema and the examples beside it."""
import json
from pathlib import Path

from jsonschema import Draft202012Validator

CONTRACTS = Path(__file__).resolve().parents[5] / "shared" / "contracts"


class Contract:
    def __init__(self, name):
        folder = CONTRACTS / name
        file, = folder.glob("*.schema.json")
        self.schema = json.loads(file.read_text())
        self.examples = [json.loads(p.read_text()) for p in sorted((folder / "golden").glob("*.json"))]

    def named(self, part, verdict="accept"):
        return [e for e in self.examples if e["verdict"] == verdict and e["schema"].endswith("/" + part)]

    def errors(self, part, value):
        check = Draft202012Validator(dict(self.schema, **{"$ref": "#/$defs/" + part}))
        return [e.message for e in check.iter_errors(value)]
