"""A hot bots source over an S3 bucket: a ``ports.HotSource``.

Loaded only when the environment names it: ``VEXA_BOT_HOT_SOURCE=s3``. It only fetches bytes and
makes links: meeting-api checks the signature, the revision floor, the schema and the bounds of everything it reads.

Environment:
- ``BOT_HOT_BUCKET`` the bucket holding rollout.json and bundles/.
- ``BOT_HOT_S3_ACCESS_KEY`` / ``BOT_HOT_S3_SECRET_KEY`` read-only credentials for the bucket. Both are required;
  no other credential source (env chain, profile, instance or pod role) is ever consulted.
- ``BOT_HOT_S3_ENDPOINT`` the object store as meeting-api reaches it (else ``S3_ENDPOINT``, else AWS S3).
- ``BOT_HOT_S3_BOT_ENDPOINT`` the object store as bots reach it, put in the bundle links, when it differs.
- ``BOT_HOT_S3_REGION`` the region links are signed for (default ``us-east-1``).

What it touches:
- ``read(key)``: only ``rollout.json`` and keys under ``bundles/``; anything else is refused before any request.
- ``link(key)``: a presigned GET, only for keys under ``bundles/``, good for ``LINK_TTL_S``.
Only GetObject is ever issued or presigned.

A bucket or credentials missing, or a botocore this module cannot use, stop meeting-api at start (the factory raises). A read that fails while it runs is
the engine's to handle: it keeps the last good rollout. Error messages name the failure class only: never a
credential, an object key, an endpoint or a link.
"""
from __future__ import annotations

import os
import re
from typing import Callable, Optional

from vexa_meeting_api.bots.hot.signed.envelope import MAX_BYTES

# A bot asks meeting-api what to run as it starts (the confirm call) and gets links made at that moment; it downloads
# them at once, with a 15 s timeout and no retry. Links made at spawn are never fetched by a bot that names a bundle.
# 300 s covers that window many times over plus a few minutes of clock skew between meeting-api and the object store,
# and bounds how long a link copied out of a pod's environment or a log stays usable.
LINK_TTL_S = 300
DEFAULT_REGION = "us-east-1"

ROLLOUT_KEY = "rollout.json"
BUNDLES_PREFIX = "bundles/"
# one or more path segments of plain characters under the prefix: no "..", no empty segment, no query or escape
_BUNDLE_KEY = re.compile(r"bundles/(?:[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*/)*[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*")

ENV_BUCKET = "BOT_HOT_BUCKET"
ENV_ACCESS_KEY = "BOT_HOT_S3_ACCESS_KEY"
ENV_SECRET_KEY = "BOT_HOT_S3_SECRET_KEY"


class HotSourceError(RuntimeError):
    """A failure whose message is safe to log: it carries no credential, object key, endpoint or link."""


def is_bundle_key(key: object) -> bool:
    return isinstance(key, str) and len(key) <= 1024 and _BUNDLE_KEY.fullmatch(key) is not None


def is_readable_key(key: object) -> bool:
    return key == ROLLOUT_KEY or is_bundle_key(key)


def _code(e: BaseException) -> str:
    """The S3 error code of a ClientError, reduced to plain characters; else the exception's class name."""
    try:
        code = str(e.response.get("Error", {}).get("Code") or "")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - not a ClientError
        code = ""
    code = re.sub(r"[^A-Za-z0-9]", "", code)[:64]
    return code or type(e).__name__


def _isolated_session():
    """A botocore session that takes no setting from an AWS environment variable, config or credentials file.

    Every session variable loses its env var and config-file name, and the two files point at the null device, so
    AWS_PROFILE, AWS_CONFIG_FILE, AWS_DEFAULT_REGION, AWS_*_ENDPOINT* and the like change nothing here. The proxy
    variables are not session variables: see ``s3_client``.
    """
    import botocore.session
    from botocore.configprovider import BOTOCORE_DEFAUT_SESSION_VARIABLES

    override = {"config_file": os.devnull, "credentials_file": os.devnull, "profile": None}
    session_vars = {name: (None, None, override.get(name, default), converter)
                    for name, (_cfg, _env, default, converter) in BOTOCORE_DEFAUT_SESSION_VARIABLES.items()}
    return botocore.session.Session(session_vars=session_vars)


def s3_client(*, endpoint_url: Optional[str], access_key: str, secret_key: str, region: str):
    """A client that holds exactly the credentials given and asks exactly the endpoint given.

    The session is handed the keys, so botocore's credential chain (env, profile files, container and instance
    metadata) is never asked; it takes no AWS setting from the environment or a file (``_isolated_session``), and
    ``ignore_configured_endpoint_urls`` keeps configured endpoints from redirecting signed requests elsewhere.
    A proxy named in HTTP_PROXY, HTTPS_PROXY or ALL_PROXY is used, except for the hosts in NO_PROXY: a service that
    reaches the store only through a proxy needs that. Over plain http such a proxy sees the request.
    Short timeouts and ONE attempt: a launch may be waiting on this read.
    """
    from botocore.config import Config

    session = _isolated_session()
    session.set_credentials(access_key, secret_key)
    return session.create_client(
        "s3", endpoint_url=endpoint_url, region_name=region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                      connect_timeout=2, read_timeout=3, retries={"total_max_attempts": 1},
                      ignore_configured_endpoint_urls=True))


class S3Source:
    def __init__(self, env: Optional[dict] = None, *, client_factory: Optional[Callable[..., object]] = None):
        env = os.environ if env is None else env
        self.bucket = (env.get(ENV_BUCKET) or "").strip()
        self._endpoint = (env.get("BOT_HOT_S3_ENDPOINT") or env.get("S3_ENDPOINT") or "").strip() or None
        # the address BOTS reach the store at, when it is not meeting-api's
        self._bot_endpoint = (env.get("BOT_HOT_S3_BOT_ENDPOINT") or "").strip() or self._endpoint
        self._region = (env.get("BOT_HOT_S3_REGION") or "").strip() or DEFAULT_REGION
        self._ak = (env.get(ENV_ACCESS_KEY) or "").strip()
        self._sk = (env.get(ENV_SECRET_KEY) or "").strip()
        missing = [k for k, v in ((ENV_BUCKET, self.bucket), (ENV_ACCESS_KEY, self._ak), (ENV_SECRET_KEY, self._sk))
                   if not v]
        if missing:
            raise HotSourceError(f"S3Source needs {', '.join(missing)}; no other credential source is used")
        if client_factory is None:
            _isolated_session()     # it reads a private name of botocore: if that moved, say so now, not at the first read
        self._factory = client_factory or s3_client
        self._client = None
        self._bots_client = None

    def __repr__(self) -> str:
        return f"S3Source(bucket={self.bucket!r})"

    def _make(self, endpoint: Optional[str]):
        return self._factory(endpoint_url=endpoint, access_key=self._ak, secret_key=self._sk, region=self._region)

    def read(self, key: str) -> Optional[bytes]:
        """The object's bytes, at most one more than the engine accepts, or None when there is no such object."""
        if not is_readable_key(key):
            raise HotSourceError("read refused: not a key this source may read")
        try:
            if self._client is None:
                self._client = self._make(self._endpoint)
            body = self._client.get_object(Bucket=self.bucket, Key=key)["Body"]
            try:
                return body.read(MAX_BYTES + 1)   # one more than signed_hot accepts, so that it refuses a larger object
            finally:
                close = getattr(body, "close", None)
                if callable(close):
                    close()
        except Exception as e:  # noqa: BLE001 - every failure leaves as a message with nothing in it to leak
            code = _code(e)
            if code in ("NoSuchKey", "404", "NotFound"):
                return None
            raise HotSourceError(f"S3 read failed: {code}") from None

    def link(self, key: str) -> str:
        """A presigned GET a bot downloads the object from, good for LINK_TTL_S; only for keys under bundles/."""
        if not is_bundle_key(key):
            raise HotSourceError("link refused: not a bundle key")
        try:
            if self._bots_client is None:
                self._bots_client = self._make(self._bot_endpoint)
            return self._bots_client.generate_presigned_url(
                "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=LINK_TTL_S)
        except Exception as e:  # noqa: BLE001
            raise HotSourceError(f"S3 link failed: {_code(e)}") from None
