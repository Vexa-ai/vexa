"""GENERATED from meetings/shared/contracts/signin.v1/signin.schema.json by gen.mjs — DO NOT EDIT.
Regenerate with: node meetings/shared/contracts/signin.v1/gen.mjs

The reason vocabularies of the sign-in admission wire (signin.v1), shared with the terminal's
clients/terminal/src/app/api/auth/signinWire.ts, which is generated from the same schema.
"""
from __future__ import annotations

from typing import Literal, Tuple

ADMITTED_REASONS: Tuple[str, ...] = ("admin", "admin-email", "admin-account", "existing-user", "allow-list", "claim-code", "invited")
AdmittedReason = Literal["admin", "admin-email", "admin-account", "existing-user", "allow-list", "claim-code", "invited"]

REFUSED_REASONS: Tuple[str, ...] = ("not-allowed",)
RefusedReason = Literal["not-allowed"]

CLAIM_REASONS: Tuple[str, ...] = ("claimed", "admin-exists", "bad-code", "not-allowed")
ClaimReason = Literal["claimed", "admin-exists", "bad-code", "not-allowed"]

SigninReason = Literal["admin", "admin-email", "admin-account", "existing-user", "allow-list", "claim-code", "invited", "not-allowed"]

CLAIM_CODE_MAX_LENGTH = 64
EMAIL_MAX_LENGTH = 320
