"""Which names say that the value beside them is a credential: ``api_key``, ``ADMIN_TOKEN``, ``x-signature``."""
from __future__ import annotations

import re

#: How a credential's name ends, lower-cased and without ``-`` and ``_``.
NAMES = ("token", "secret", "password", "passwd", "pwd", "passcode", "passphrase", "apikey", "accesskey",
         "secretkey", "privatekey", "signingkey", "credential", "jwt", "zak", "authorization", "signature",
         "cookie", "tokens", "secrets", "passwords", "credentials", "cookies")
#: The plural endings, under which a short number is a count.
PLURAL = ("tokens", "secrets", "passwords", "credentials", "cookies")
#: The same as ``NAMES``, but only as the whole name or after a "_": ordinary words end in it.
WORDS = ("sig",)
#: A name/value pair, as an environment variable or a header is listed.
PAIR_NAMES = ("name", "key", "header", "field", "variable", "param", "parameter")
PAIR_VALUE = "value"



_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
_COUNT = re.compile(r"\d{1,9}")


def is_credential_name(name: object) -> bool:
    """``name`` ends as a credential's name does. Only its last 64 characters are read."""
    if not isinstance(name, str):
        return False
    n = name[-64:].lower().replace("-", "_")
    return n.replace("_", "").endswith(NAMES) or any(n == w or n.endswith("_" + w) for w in WORDS)


def is_count(name: object, value: object) -> bool:
    """``max_tokens`` = 5: how many, not which."""
    return (isinstance(name, str) and name[-64:].lower().endswith(PLURAL)
            and bool(_COUNT.fullmatch(str(value) if type(value) is int else value if isinstance(value, str) else "")))


def names_a_credential(value: object) -> bool:
    """``value`` is itself a credential's name and nothing more: ``ADMIN_TOKEN``, ``x-api-key``."""
    return isinstance(value, str) and bool(_NAME.fullmatch(value)) and is_credential_name(value)
