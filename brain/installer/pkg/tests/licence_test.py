"""python3 pkg/tests/licence_test.py (or python3 -m pytest pkg/tests/licence_test.py) · vexa-licence.v1: the offline verifier.
Every key here is made in memory by the test and thrown away: none is trusted by any release, none is written anywhere."""
import datetime, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pkg import licence as L

import random
UTC = datetime.timezone.utc
ASK = dict(product="brain-addon", instances_running=1)                   # what every caller passes
NOW = datetime.datetime(2027, 6, 1, 12, 0, tzinfo=UTC)


def keypair():
    sk = Ed25519PrivateKey.generate()
    return sk, sk.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


SK, PK = keypair()
OTHER_SK, OTHER_PK = keypair()


def ent(**over):
    e = {"v": 1, "key": L.key_id(PK), "org": "Acme GmbH", "instances": 2, "not_after": "2027-12-31",
         "products": ["brain-addon", "supported-build"]}
    e.update(over)
    return {k: v for k, v in e.items() if v is not None}


def issue(e, sk=SK, payload=None):
    p = L.b64u(payload if payload is not None else L.canonical(e))
    return L.PREFIX + p + "." + L.b64u(sk.sign(L.signed_bytes(p)))


def ok(text, keys=(PK,), now=NOW, **kw):
    return L.verify(text, keys, now, **dict(ASK, **kw))


def refused(reason, text, keys=(PK,), **kw):
    try:
        L.verify(text, keys, kw.pop("now", NOW), **dict(ASK, **kw))
    except L.LicenceError as err:
        assert err.reason == reason, (reason, str(err))
        return str(err)
    raise AssertionError("accepted, expected refusal: " + reason)


def test_accepts_and_returns_the_entitlement():
    e = ent()
    assert L.verify(issue(e), [PK], NOW, product="brain-addon", instances_running=2) == e
    assert ok(issue(e), [L.b64u(OTHER_PK), L.b64u(PK)]) == e            # keys as base64url, among others


def test_last_day_is_inside_and_the_next_is_expired():
    t = issue(ent())
    ok(t, now=datetime.datetime(2027, 12, 31, 23, 59, 59, tzinfo=UTC))
    refused("expired", t, now=datetime.datetime(2028, 1, 1, tzinfo=UTC))
    ok(t, now=datetime.datetime(2028, 1, 1, 1, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=2))))  # 23:00Z


def test_bound_install():
    t = issue(ent(install="inst-7f3a"))
    assert ok(t, install_id="inst-7f3a")["install"] == "inst-7f3a"
    refused("install", t, install_id="inst-other")
    refused("install", t)                                               # bound, and no install id given
    ok(issue(ent()), install_id="any")                                   # unbound: any install


def test_product_and_instances():
    refused("product", issue(ent()), product="meeting-bots")
    refused("instances", issue(ent()), instances_running=3)


def test_unknown_key_and_no_trusted_keys():
    refused("key", issue(ent()), keys=(OTHER_PK,))
    refused("key", issue(ent()), keys=L.TRUSTED_KEYS)
    assert L.TRUSTED_KEYS == ()


def test_bad_signature():
    refused("signature", issue(ent(), sk=OTHER_SK))                     # names PK's id, signed by another key
    t = issue(ent())
    p, s = t[len(L.PREFIX):].split(".")
    tampered = L.b64u(L.canonical(ent(instances=99)))
    refused("signature", L.PREFIX + tampered + "." + s)
    flipped = bytearray(L.unb64u(s)); flipped[0] ^= 1
    refused("signature", L.PREFIX + p + "." + L.b64u(bytes(flipped)))
    other_prefix = L.b64u(SK.sign(p.encode()))                          # a signature over the payload alone is not v1's
    refused("signature", L.PREFIX + p + "." + other_prefix)


def test_bad_form():
    good = issue(ent())
    p, s = good[len(L.PREFIX):].split(".")
    for t in ["", "vexa-licence.v2." + p + "." + s, L.PREFIX + p, L.PREFIX + p + "." + s + ".x", L.PREFIX + p + "=." + s,
              L.PREFIX + p + "." + s[:-4], L.PREFIX + "!!." + s, "x" * (L.MAX_TEXT + 1), None]:
        refused("form", t)
    spaced = json.dumps(ent()).encode()                                 # signed, but not canonical
    refused("form", issue(None, payload=spaced))
    refused("form", issue(None, payload=b"\xff"))
    refused("form", issue(None, payload=b"[1]"))
    for bad in [dict(v=2), dict(v=True), dict(instances=0), dict(instances=True), dict(instances=1.5), dict(org=""),
                dict(not_after="2027-02-30"), dict(not_after="2027-12-31T00:00:00Z"), dict(products=[]),
                dict(products=["b", "a"]), dict(products=["a", "a"]), dict(products=["Brain"]), dict(install=""),
                dict(key="00"), dict(extra=1), dict(org=None), dict(v=1.0), dict(not_after="２０２７-12-31")]:
        refused("form", issue(ent(**bad)))


def raw(**fields):
    """A payload written by hand as canonical ASCII JSON, for values canonical() cannot encode."""
    e = ent(**fields)
    return json.dumps(e, sort_keys=True, separators=(",", ":")).encode("ascii")


def test_overflow_and_lone_surrogate_are_form():
    refused("form", issue(ent(not_after="9999-12-31")))                 # no next day: OverflowError inside
    ok(issue(ent(not_after="9999-12-30")), now=NOW)
    for f in ("org", "install"):
        refused("form", issue(None, payload=raw(**{f: "Acme \ud800"})))  # a lone surrogate, escaped in JSON
    refused("form", issue(None, payload=b"[" * 3000 + b"]" * 3000))      # nesting past the recursion limit


def test_no_other_exception_for_any_text():
    rnd = random.Random(7)
    good = issue(ent())
    alphabet = L.PREFIX + "ABCxyz019-_.=+/ \x00\ud800é"
    for _ in range(3000):
        t = list(good)
        for _ in range(rnd.randint(1, 4)):
            t[rnd.randrange(len(t))] = rnd.choice(alphabet)
        texts = ["".join(t), "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 80)))]
        payload = bytes(rnd.randrange(256) for _ in range(rnd.randint(0, 40)))
        texts.append(issue(None, payload=payload))
        for x in texts:
            try:
                ok(x)
            except L.LicenceError:
                pass


def test_messages_are_clean():
    msg = refused("product", issue(ent()), product="x\x1b[31m\nforged\u2028\ud800")
    assert not any(c in msg for c in "\x1b\n\u2028\ud800"), repr(msg)
    assert "\\u001b" in msg


def caller_error(**kw):
    try:
        L.verify(issue(ent()), [PK], kw.pop("now", NOW), **kw)
    except L.LicenceError as err:
        raise AssertionError("a caller mistake was read as a refusal: %s" % err)
    except ValueError:
        return
    raise AssertionError("accepted a caller mistake: %r" % kw)


def test_caller_mistakes_are_value_errors():
    caller_error(now=datetime.datetime(2027, 6, 1), **ASK)               # naive now
    caller_error(instances_running=1)                                    # product missing
    caller_error(product=None, instances_running=1)
    caller_error(product="brain-addon")                                  # instances_running missing
    caller_error(product="brain-addon", instances_running=None)
    caller_error(product="brain-addon", instances_running=True)
    caller_error(product="brain-addon", instances_running=0)


def test_importing_pkg_licence_does_not_need_cryptography():
    import subprocess
    code = ("import sys; sys.modules['cryptography'] = None; sys.path.insert(0, %r); import pkg.licence as L; "
            "assert L.PREFIX" % where.INSTALLER)
    subprocess.run([sys.executable, "-c", code], check=True)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
