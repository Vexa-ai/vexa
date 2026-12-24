"""Make and sign a list of the outside (signed_list.py), for a deployment that signs its own.

    python -m vexa_broker.outside.sign draft 1 > list.json                   what the image says, to be added to
    python -m vexa_broker.outside.sign sign list.json private.pem <folder>   signs it for 23 hours and lays it in the folder

The folder is the source, or is copied to it, `current` last. Sign again under the next number (`"revision"`) before the 23 hours end.
"""
from __future__ import annotations

import base64
import json
import sys
import time
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .signed_list import CONTRACT, MAX_LIFE, digest, lost, of_image, opened


def draft(revision: int) -> bytes:
    """A list that says exactly what the image says."""
    return json.dumps({"contract": CONTRACT, "revision": revision, "not_after": 0, **of_image()}, ensure_ascii=False, indent=1).encode() + b"\n"


def sign(raw: bytes, key: Ed25519PrivateKey) -> bytes:
    """What `<number>.sig` holds for these bytes."""
    return base64.b64encode(key.sign(digest(raw))) + b"\n"


def lay(folder: Path, raw: bytes, key: Ed25519PrivateKey) -> int:
    """The list, its signature and then `current` in the folder; the list ends 23 hours from now."""
    read = json.loads(raw)
    raw = json.dumps({**read, "not_after": int(time.time()) + MAX_LIFE - 3600}, ensure_ascii=False).encode()
    listed = opened(raw)
    gone = lost(listed.documents, of_image()) if listed.documents is not None else ""
    if gone:
        raise ValueError("it takes away the image's own " + gone)
    folder.mkdir(parents=True, exist_ok=True)
    folder.joinpath(f"{listed.revision}.json").write_bytes(raw)
    folder.joinpath(f"{listed.revision}.sig").write_bytes(sign(raw, key))
    folder.joinpath("current").write_text(f"{listed.revision}\n", encoding="ascii")
    return listed.revision


def main(argv: list) -> int:
    if len(argv) == 2 and argv[0] == "draft" and argv[1].isdecimal():
        sys.stdout.buffer.write(draft(int(argv[1])))
        return 0
    if len(argv) == 4 and argv[0] == "sign":
        key = serialization.load_pem_private_key(Path(argv[2]).read_bytes(), None)
        if not isinstance(key, Ed25519PrivateKey):
            raise SystemExit("not an Ed25519 private key")
        lay(Path(argv[3]), Path(argv[1]).read_bytes(), key)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
