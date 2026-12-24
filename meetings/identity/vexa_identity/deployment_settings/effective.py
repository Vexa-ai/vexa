"""A person's choice over the platform's default, field by field."""
from vexa_identity.deployment_settings.settings import MODELS_FIELDS

#: The models fields that belong to an endpoint: its credential and its server-specific request
#: fields. They follow the endpoint's owner, never the field-by-field merge.
_ENDPOINT_BOUND_MODEL_FIELDS = ("api_key", "extra_body")


def resolve_effective(user_cfg: dict, platform_cfg: dict, fields: tuple) -> dict:
    """FIELD-BY-FIELD user > platform. Only set fields appear — env fallback stays downstream."""
    out: dict = {}
    for field in fields:
        value = user_cfg.get(field) or platform_cfg.get(field)
        if value:
            out[field] = value
    return out


def effective_models(user_cfg: dict, platform_cfg: dict) -> dict:
    """The person's effective Settings → Models: user over platform, field by field — except that a
    person who names their OWN endpoint (``base_url``) brings that endpoint's credential and request
    fields too. Those are never filled from the platform record, which holds the operator's for the
    operator's endpoint; the same rule bot-context applies to a person's transcription URL."""
    out = resolve_effective(user_cfg, platform_cfg, MODELS_FIELDS)
    if str(user_cfg.get("base_url") or "").strip():
        for field in _ENDPOINT_BOUND_MODEL_FIELDS:
            if user_cfg.get(field):
                out[field] = user_cfg[field]
            else:
                out.pop(field, None)
    return out
