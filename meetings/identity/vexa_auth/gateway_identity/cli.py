"""`python -m vexa_auth.gateway_identity.cli keygen SIGNING PUBLIC`: the install-time key generator.

Prints which file it wrote, never a key.
"""
from __future__ import annotations

import sys

from vexa_auth.gateway_identity.keys import KeyUnavailable, write_keypair


def main(argv: list) -> int:
    """0 when the pair is in place, 1 when the signing key does not load, 2 on wrong usage."""
    if len(argv) != 4 or argv[1] != "keygen":
        print("usage: python -m vexa_auth.gateway_identity.cli keygen <signing-key.pem> <public-key.pem>", file=sys.stderr)
        return 2
    try:
        generated = write_keypair(argv[2], argv[3])
    except (KeyUnavailable, OSError) as e:
        print(f"identity keygen: {e}", file=sys.stderr)
        return 1
    print(f"identity keygen: {'generated a new signing key' if generated else 'kept the signing key'};"
          f" public key at {argv[3]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
