#!/usr/bin/env python3
"""The shared library against the contract copies of the same rules.

Services of meetings import ``vexa_shared``; other services keep a copy of the contract's file. Until
no copy is left the two must say the same: every function, class and constant that both define is
compared without its docstring and without a leading underscore in a name. Prints one line for each
that differs and exits 1.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
CONTRACTS, LIBRARY = "meetings/shared/contracts", "meetings/shared/library/vexa_shared"
PAIRS = {
    f"{CONTRACTS}/config.v1/preflight.py": f"{LIBRARY}/settings_check",
    f"{CONTRACTS}/outbound-url.v1/ssrf.py": f"{LIBRARY}/outbound_url",
}

#: Where the library is ahead of the contract's file on purpose: no error text of a live check is shown, a redirect
#: keeps no earlier host's TLS name, a host is dialled at its next checked address when one does not connect, a
#: redirect of a live check is a fault of the configuration, the check of the settings names every mistake at once,
#: and `checked` waits for a host's lookup for a limited time and tells a host with no address from a refused one.
#: Which addresses `checked` refuses is still held: the functions it asks are compared here, and both files answer
#: the contract's golden vectors.
AHEAD = {"http_probe", "build_pinned_transport", "build_pinned_sync_transport", "checked", "is_set"}


class _Plain(ast.NodeTransformer):
    def visit_Name(self, node):
        node.id = node.id.lstrip("_") or node.id
        return node


def definitions(path: Path) -> dict:
    tree = _Plain().visit(ast.parse(path.read_text(), filename=str(path)))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and ast.get_docstring(node) is not None:
            node.body = node.body[1:] or [ast.Pass()]
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            node.name = node.name.lstrip("_")
            out[node.name] = ast.unparse(node)
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            out[node.targets[0].id] = ast.unparse(node.value)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value:
            out[node.target.id] = ast.unparse(node.value)
    return out


def differences() -> list:
    found = []
    for contract, library in PAIRS.items():
        missing = [path for path in (contract, library) if not (ROOT / path).exists()]
        if missing:
            found.append(f"{' and '.join(missing)} not found: name where the pair stands now")
            continue
        ours: dict = {}
        for path in sorted((ROOT / library).glob("*.py")):
            ours.update(definitions(path))
        theirs = definitions(ROOT / contract)
        both = [name for name in theirs if name in ours and name not in AHEAD]
        if not both:
            found.append(f"{library} defines nothing that {contract} does")
        found += [f"{name}: {library} and {contract} differ" for name in both if ours[name] != theirs[name]]
    return found


if __name__ == "__main__":
    lines = differences()
    print("\n".join(lines))
    sys.exit(1 if lines else 0)
