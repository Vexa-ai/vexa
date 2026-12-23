"""The stored form of an API key or a browser session: SHA-256 of its value, as 64 hex characters.

A key's value is `vxa_<scope>_` and 32 characters drawn by `secrets.choice` from 62 letters and digits
(`token_scope.generate_prefixed_token`): 32 * log2(62) = 190 bits of randomness. No list of likely
values exists to try against a stolen hash, so a slow, salted password hash would add nothing, and
an unsalted one is what lets a presented key be found by an index (`api_tokens.token_hash`).

`token_hash_sql` is the same function in Postgres, so existing rows are hashed without their values
leaving the database (MIGRATION-0013).
"""
import hashlib


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def token_hash_sql(column: str) -> str:
    return f"encode(sha256(convert_to({column}, 'UTF8')), 'hex')"
