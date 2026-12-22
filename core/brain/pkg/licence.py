"""pkg.licence · vexa-licence.v1: a signed entitlement, checked offline.

One generic check for "a signed release, entitled for this install". Nothing here issues a licence (the root-held signing tool
does) and nothing here is wired into install yet; no package checks a licence.

The text form, one line of ASCII:

    vexa-licence.v1.<payload>.<signature>

  payload    base64url, no padding, of the entitlement as canonical JSON: UTF-8, keys sorted, separators "," and ":", no spaces
  signature  base64url, no padding, of the 64-byte Ed25519 signature over the ASCII bytes "vexa-licence.v1.<payload>"
             (the prefix is signed too, so a v1 signature cannot be read as any other format's)

The entitlement (every field required but `install`; no other field is accepted):

    v          1
    key        the signing key's id: the first 16 hex digits of sha256(raw 32-byte Ed25519 public key)
    org        the organisation it is issued to, 1..200 characters
    instances  how many installs may run under it, an integer >= 1
    not_after  RFC 3339 full-date, UTC ("2027-12-31"): valid through the end of that day, 23:59:59Z
    products   the products it entitles, a non-empty list of distinct names [a-z0-9][a-z0-9-]{0,63}, sorted
    install    optional: the one install id it is bound to, 1..200 characters

verify() returns the entitlement (a dict) or raises LicenceError, whose .reason is one of REASONS; for any input text no other
exception leaves it (a caller's own mistake, such as a naive now or a missing product, is a plain ValueError).

Wiring (a later step): the gate that calls verify() ships switched off, as a setting only
the operator's flag turns on.
"""
import base64, binascii, datetime, hashlib, json, re

PREFIX = "vexa-licence.v1."
MAX_TEXT = 8192                      # a guard against one oversized input, not a limit
TRUSTED_KEYS = ()                    # base64url raw Ed25519 public keys; empty until the issuing tool makes the first key
FIELDS = {"v", "key", "org", "instances", "not_after", "products", "install"}
REQUIRED = FIELDS - {"install"}
PRODUCT = re.compile(r"[a-z0-9][a-z0-9-]{0,63}\Z")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
B64U = re.compile(r"[A-Za-z0-9_-]*\Z")
REASONS = {
    "form": "not a vexa-licence.v1 text, or its entitlement is malformed",
    "key": "signed by a key this release does not trust",
    "signature": "the signature does not match the entitlement",
    "expired": "past its not_after date",
    "install": "bound to another install",
    "product": "this product is not entitled",
    "instances": "more installs are running than it entitles",
}


CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]")


def clean(text, most=120):
    """Text fit to print in a message: control, escape and lone surrogate characters shown as \\uXXXX, at most `most` long."""
    text = str(text)[:most]
    return CONTROL.sub(lambda m: "\\u%04x" % ord(m.group()), text)


class LicenceError(ValueError):
    def __init__(self, reason, detail=""):
        self.reason = reason
        detail = clean(detail) if detail else ""
        super().__init__("licence refused (%s): %s%s" % (reason, REASONS[reason], ": " + detail if detail else ""))


def b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64u(text):
    if not isinstance(text, str) or not B64U.match(text) or len(text) % 4 == 1:
        raise LicenceError("form", "not base64url")
    try:
        data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError):
        raise LicenceError("form", "not base64url")
    if b64u(data) != text:
        raise LicenceError("form", "base64url not in its one form")
    return data


def canonical(entitlement):
    """The exact payload bytes the issuer signs: canonical JSON of the entitlement."""
    return json.dumps(entitlement, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def signed_bytes(payload_b64):
    """What the Ed25519 signature covers: the prefix and the payload, as ASCII."""
    return (PREFIX + payload_b64).encode("ascii")


def key_id(public_raw):
    return hashlib.sha256(public_raw).hexdigest()[:16]


def _raw_key(k):
    raw = k if isinstance(k, (bytes, bytearray)) else unb64u(k)
    if len(raw) != 32:
        raise ValueError("an Ed25519 public key is 32 bytes")
    return bytes(raw)


def _end_of(day):
    try:
        d = datetime.date.fromisoformat(day)
        return datetime.datetime(d.year, d.month, d.day, tzinfo=datetime.timezone.utc) + datetime.timedelta(days=1)
    except (ValueError, OverflowError):
        raise LicenceError("form", "not_after is not a date with a next day")


def _check_shape(e):
    if not isinstance(e, dict):
        raise LicenceError("form", "the entitlement is not an object")
    extra, missing = set(e) - FIELDS, REQUIRED - set(e)
    if extra or missing:
        raise LicenceError("form", "fields: unknown %s, missing %s" % (sorted(extra), sorted(missing)))
    if type(e["v"]) is not int or e["v"] != 1:
        raise LicenceError("form", "v is not 1")
    if not isinstance(e["key"], str) or not re.fullmatch(r"[0-9a-f]{16}", e["key"]):
        raise LicenceError("form", "key is not a key id")
    for f in ("org", "install"):
        if f in e and not (isinstance(e[f], str) and 1 <= len(e[f]) <= 200):
            raise LicenceError("form", "%s is not a text of 1..200 characters" % f)
        if f in e and re.search(r"[\ud800-\udfff]", e[f]):
            raise LicenceError("form", "%s holds a lone surrogate, not UTF-8" % f)
    if not isinstance(e["instances"], int) or isinstance(e["instances"], bool) or e["instances"] < 1:
        raise LicenceError("form", "instances is not an integer >= 1")
    if not isinstance(e["not_after"], str) or not DATE.match(e["not_after"]):
        raise LicenceError("form", "not_after is not YYYY-MM-DD")
    _end_of(e["not_after"])
    p = e["products"]
    if (not isinstance(p, list) or not p or not all(isinstance(x, str) and PRODUCT.match(x) for x in p)
            or p != sorted(set(p))):
        raise LicenceError("form", "products is not a sorted list of distinct product names")


def verify(text, public_keys, now, install_id=None, product=None, instances_running=None):
    """The entitlement in `text`, or LicenceError. `public_keys`: the trusted keys (raw bytes or base64url); `now`: an aware
    datetime; `install_id`: this install, required when the licence is bound to one; `product` (required): the product asking;
    `instances_running` (required): how many installs run under it now, this one included."""
    if not isinstance(now, datetime.datetime) or now.tzinfo is None:
        raise ValueError("now must be an aware datetime")
    if not isinstance(product, str) or not product:
        raise ValueError("product is required: the product asking")
    if type(instances_running) is not int or instances_running < 1:
        raise ValueError("instances_running is required: an integer >= 1, this install included")
    from cryptography.exceptions import InvalidSignature      # here, so importing pkg does not need cryptography
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if not isinstance(text, str) or len(text) > MAX_TEXT or not text.startswith(PREFIX):
        raise LicenceError("form", "no %s prefix" % PREFIX)
    parts = text[len(PREFIX):].split(".")
    if len(parts) != 2:
        raise LicenceError("form", "not <payload>.<signature>")
    payload_b64, sig_b64 = parts
    payload, sig = unb64u(payload_b64), unb64u(sig_b64)
    if len(sig) != 64:
        raise LicenceError("form", "the signature is not 64 bytes")
    try:
        e = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise LicenceError("form", "the payload is not JSON")
    _check_shape(e)
    try:
        same = canonical(e) == payload
    except UnicodeEncodeError:
        same = False
    if not same:
        raise LicenceError("form", "the payload is not canonical JSON")
    keys = {key_id(r): r for r in map(_raw_key, public_keys)}
    if e["key"] not in keys:
        raise LicenceError("key", e["key"])
    try:
        Ed25519PublicKey.from_public_bytes(keys[e["key"]]).verify(sig, signed_bytes(payload_b64))
    except InvalidSignature:
        raise LicenceError("signature")
    if now >= _end_of(e["not_after"]):
        raise LicenceError("expired", e["not_after"])
    if "install" in e and install_id != e["install"]:
        raise LicenceError("install")
    if product not in e["products"]:
        raise LicenceError("product", product)
    if instances_running > e["instances"]:
        raise LicenceError("instances", "%d running, %d entitled" % (instances_running, e["instances"]))
    return e
