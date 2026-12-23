"""signed_hot: which document is accepted, how often it is read, and what serves when it is not.

OFFLINE: an injected reader and clock. Keys are made here.
"""
from __future__ import annotations

import asyncio
import base64
import gc
import hashlib
import json
import threading
import time
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ec import SECP256R1, generate_private_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from vexa_meeting_api.bots.hot import signed as sh
from vexa_meeting_api.bots.hot.signed import refusal_log, signed_file
from vexa_meeting_api.bots.hot.signed.source_read import MAX_HUNG
from doubles.places import SERVICE

VECTORS = json.loads((SERVICE / "doubles" / "signed_hot.vectors.json").read_text())

KEY = Ed25519PrivateKey.generate()
KEYS = {"k": KEY.public_key()}
SCHEMA = "example.v1"
run = asyncio.run


def doc(rev=4, **over):
    return {"schema": SCHEMA, "rev": rev, **over}


def sign(d, key=KEY, key_id="k", schema=SCHEMA):
    payload = json.dumps(d)
    signature = key.sign(f"{schema}\n{payload}".encode())
    return json.dumps({"payload": payload, "key_id": key_id, "signature": base64.b64encode(signature).decode()}).encode()


def sha(d, schema=SCHEMA):
    return hashlib.sha256(f"{schema}\n{json.dumps(d)}".encode()).hexdigest()


class Bucket:
    def __init__(self, content=None):
        self.content, self.reads = content, 0

    def __call__(self, key):
        assert key == "example.json"
        self.reads += 1
        if isinstance(self.content, Exception):
            raise self.content
        return self.content


def hot(bucket, now=None, **kw):
    clock = {"clock": lambda: now[0]} if now is not None else {}
    return sh.SignedHotFile(**{**dict(key="example.json", schema=SCHEMA, keys=KEYS, reader=bucket,
                                      event="example_refused", span="example"), **clock, **kw})


def test_read_once_per_ttl_and_a_bad_document_keeps_the_last_good_one():
    now, b = [0.0], Bucket(sign(doc()))
    h = hot(b, now)
    assert run(h.current())["rev"] == 4 and run(h.current())["rev"] == 4 and b.reads == 1
    tampered = json.loads(sign(doc(5)))
    tampered["payload"] = tampered["payload"].replace('"rev": 5', '"rev": 6')
    for bad in (OSError("down"), b"not json", b"[]", b"{}", json.dumps(tampered).encode(),
                sign(doc(5), Ed25519PrivateKey.generate()), sign(doc(5), key_id="other"),
                sign(doc(5), schema="other.v1"), sign({"schema": "other.v1", "rev": 5}), sign([]),
                sign(doc("5")), sign(doc(True)), sign(doc(3)), None, b" " * (sh.MAX_BYTES + 1)):
        b.content = bad
        now[0] += sh.TTL_S + 1
        n = b.reads
        assert run(h.current())["rev"] == 4, bad
        assert run(h.current())["rev"] == 4 and b.reads == n + 1     # not a read per call while it fails
    b.content = sign(doc(5))
    now[0] += sh.RETRY_S + 1
    assert run(h.current())["rev"] == 5


@pytest.mark.parametrize("v", VECTORS["cases"], ids=lambda v: v["name"])
def test_signed_hot_v1_vectors(v):
    async def used():
        return v["min_rev"], None

    keys = sh.trusted_keys(json.dumps(VECTORS["keys"]), name="vectors")
    got = run(hot(Bucket(base64.b64decode(v["object_base64"])), keys=keys, schema=VECTORS["schema"], last_used=used).current())
    assert (None if got is None else got["rev"]) == v["accepted_rev"], v["why"]


def test_a_document_signed_for_one_schema_is_not_another():
    both = sign(doc(), schema="other.v1")
    with pytest.raises(InvalidSignature):
        sh.open_signed(both, KEYS, SCHEMA)


def test_with_no_document_there_is_none():
    assert run(hot(Bucket(None)).current()) is None
    assert run(hot(Bucket(OSError("down"))).current()) is None
    assert run(hot(Bucket(sign(doc())), keys={}).current()) is None


def test_the_callers_validator_refuses():
    def validate(d):
        if d["cap"] > 10:
            raise ValueError("cap")

    now, b = [0.0], Bucket(sign(doc(cap=5)))
    h = hot(b, now, validate=validate)
    assert run(h.current())["cap"] == 5
    b.content = sign(doc(6, cap=50))
    now[0] += sh.TTL_S + 1
    assert run(h.current())["cap"] == 5
    # a refused revision is not a used one: a lower number above the last good one is still taken
    b.content = sign(doc(5, cap=9))
    now[0] += sh.RETRY_S + 1
    assert run(h.current())["cap"] == 9


def test_a_validator_that_answers_anything_refuses():
    async def forgot_it_is_not_awaited(d):
        raise ValueError("never runs")

    for wrong in (forgot_it_is_not_awaited, lambda d: False, lambda d: True):
        assert run(hot(Bucket(sign(doc())), validate=wrong).current()) is None


def test_the_document_itself_is_checked_not_only_its_order():
    for bad in (doc(True), doc("5"), doc(5.0), {"schema": SCHEMA}, {"schema": "other.v1", "rev": 5}, [1]):
        with pytest.raises(sh.Refused):
            sh.open_signed(sign(bad), KEYS, SCHEMA)
    whole = sign(doc(pad="x" * sh.MAX_BYTES))
    with pytest.raises(sh.Refused, match="bytes"):
        sh.open_signed(whole, KEYS, SCHEMA)


def test_a_restart_refuses_a_revision_older_than_one_already_used():
    async def used():
        return 5, None

    assert run(hot(Bucket(sign(doc(4))), last_used=used).current()) is None
    assert run(hot(Bucket(sign(doc(5))), last_used=used).current())["rev"] == 5


def test_another_document_under_the_revision_in_use_is_refused(capsys):
    other = Ed25519PrivateKey.generate()
    now, b = [0.0], Bucket(sign(doc(4, value=1)))
    h = hot(b, now, keys={**KEYS, "second": other.public_key()})

    def read(content):
        b.content = content
        now[0] += sh.TTL_S + 1
        return run(h.current())

    assert h.in_use is None
    assert run(h.current())["value"] == 1 and h.in_use == (4, sha(doc(4, value=1)))
    assert read(sign(doc(4, value=2)))["value"] == 1
    assert [x["fields"]["error"] for x in said(capsys)] == [
        "Refused: another document under a used revision: "
        f"4, sha256 {sha(doc(4, value=2))}, {sha(doc(4, value=1))} was used"]
    assert type(read(sign(doc(4, value=1.0)))["value"]) is int and len(said(capsys)) == 1  # equal to Python, other bytes: another document
    assert read(sign(doc(4, value=1)))["value"] == 1
    assert read(sign(doc(4, value=3)))["value"] == 1 and len(said(capsys)) == 1        # the read before it was good
    assert read(sign(doc(4, value=1), other, "second"))["value"] == 1                  # the same bytes, signed again
    assert read(sign(doc(4, value=4)))["value"] == 1 and len(said(capsys)) == 1
    assert h.in_use == (4, sha(doc(4, value=1)))
    assert read(sign(doc(5, value=5)))["value"] == 5 and h.in_use == (5, sha(doc(5, value=5)))
    assert read(sign(doc(5, value=6)))["value"] == 5


def test_another_document_under_a_used_revision_is_refused_after_a_restart_too():
    def after(*stored):
        async def used():
            return stored

        return lambda d: run(hot(Bucket(sign(d)), last_used=used).current())

    took = after(5, sha(doc(5, value=1)))
    assert took(doc(5, value=2)) is None and took(doc(5, value=1))["value"] == 1 and took(doc(6, value=2))["value"] == 2


def test_a_revision_stored_without_its_hash_is_accepted_and_said_once(capsys):
    async def used():
        return 5, None

    now, b = [0.0], Bucket(sign(doc(4)))
    h = hot(b, now, last_used=used)
    assert run(h.current()) is None and said(capsys, "example_refused_not_compared") == []
    for value, got in ((2, 2), (2, 2), (3, 2)):                         # from then on its hash is known
        b.content = sign(doc(5, value=value))
        now[0] += sh.TTL_S + 1
        assert run(h.current())["value"] == got
    assert [x["level"] for x in said(capsys, "example_refused_not_compared")] == ["warning"]
    run(hot(Bucket(sign(doc(0)))).current())
    run(hot(Bucket(sign(doc(6))), last_used=used).current())
    assert said(capsys, "example_refused_not_compared") == []           # nothing stored, or a newer one


def test_a_stored_revision_that_comes_while_a_document_is_read_is_not_lowered_by_it(capsys):
    def late(d):
        h._floor.newest = (9, None)                        # what a read left behind does when it ends at this moment

    now, b = [0.0], Bucket(sign(doc(8)))
    h = hot(b, now, validate=late)
    assert run(h.current()) is None and h._floor.newest == (9, None) and h.in_use is None
    assert [x["fields"]["error"] for x in said(capsys)] == ["Refused: an older revision: 8, 9 was already used"]


def test_the_last_good_document_has_no_maximum_age_and_its_age_is_told(capsys):
    now, b = [0.0], Bucket(sign(doc()))
    h = hot(b, now)

    def at(t, content):
        now[0], b.content = t, content
        return run(h.current())

    assert h.age_s() is None
    assert at(0, sign(doc()))["rev"] == 4 and h.age_s() == 0
    assert at(100, sign(doc()))["rev"] == 4 and h.age_s() == 0          # the same bytes again are a good read
    down = OSError("down")
    assert at(699, down)["rev"] == 4 and h.age_s() == 599 and said(capsys, "example_refused_stale") == []
    assert at(705, sign(doc(3)))["rev"] == 4 and h.age_s() == 605       # what is refused is no good read either
    assert at(90_000, down)["rev"] == 4
    assert [(x["level"], x["fields"]) for x in said(capsys, "example_refused_stale")] == [
        ("error", {"age_s": 605, "keeping_rev": 4})]
    assert at(90_100, sign(doc()))["rev"] == 4 and h.age_s() == 0
    assert [(x["level"], x["fields"]) for x in said(capsys, "example_refused_fresh")] == [
        ("info", {"after_s": 90_000, "keeping_rev": 4})]
    assert at(90_200, sign(doc()))["rev"] == 4 and said(capsys, "example_refused_fresh") == []
    at(90_800, down)
    assert len(said(capsys, "example_refused_stale")) == 1              # the next outage is said again


def test_hours_without_a_caller_are_no_outage(capsys):
    now, b = [0.0], Bucket(sign(doc()))
    h = hot(b, now)
    run(h.current())
    now[0] = 3600.0
    assert h.age_s() == 3600
    assert run(h.current())["rev"] == 4 and h.age_s() == 0
    assert said(capsys, "example_refused_stale") == []


def test_callers_that_waited_together_read_the_pair_of_the_document_they_got():
    now, b = [0.0], Bucket(sign(doc(4)))
    h = hot(b, now)

    async def ask():
        d = await h.current()
        return d["rev"], h.in_use

    async def go():
        for content, rev in ((doc(4), 4), (doc(5), 5), (doc(3), 5), (doc(5, value=1), 5)):      # the last two are refused
            b.content = sign(content)
            assert await asyncio.gather(*[ask() for _ in range(20)]) == [(rev, (rev, sha(doc(rev))))] * 20
            now[0] += sh.TTL_S + 1

    run(go())


def test_a_bucket_that_is_away_from_the_start_is_told_too_and_an_empty_one_is_not(capsys):
    now, b = [1000.0], Bucket(OSError("down"))
    h = hot(b, now, stale_after_s=50)
    assert run(h.current()) is None and h.age_s() == 0 and h.in_use is None
    now[0] += 50
    assert run(h.current()) is None and h.age_s() == 50 and len(said(capsys, "example_refused_stale")) == 1
    b.content = None
    now[0] += 50
    assert run(h.current()) is None and h.age_s() == 0 and len(said(capsys, "example_refused_fresh")) == 1


def test_an_unreadable_floor_accepts_nothing_until_it_can_be_read():
    answers = [OSError("db"), (5, None)]

    async def used():
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    now, b = [0.0], Bucket(sign(doc(4)))
    h = hot(b, now, last_used=used)
    assert run(h.current()) is None and b.reads == 0
    now[0] += sh.RETRY_S + 1
    assert run(h.current()) is None and b.reads == 1


def said(capsys, event="example_refused"):
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines() if "example_refused" in x]
    return [x for x in lines if x["event"] == event]


def test_each_kind_of_failure_is_said_once_per_run_of_them(capsys):
    now, b = [0.0], Bucket(OSError("down"))
    h = hot(b, now)

    def three(content):
        b.content = content
        for _ in range(3):
            run(h.current())
            now[0] += sh.TTL_S + 1
        return [x["fields"]["error"] for x in said(capsys)]

    assert three(OSError("down")) == ["OSError"]
    assert three(sign(doc(5), Ed25519PrivateKey.generate())) == ["InvalidSignature"]   # seen during the outage
    assert three(OSError("down")) == []
    assert three(sign(doc(5))) == []
    assert three(OSError("down")) == ["OSError"]                                       # a new run is said again


def test_each_refused_document_is_said_once_by_revision_and_sha256(capsys):
    def no_odd(d):
        if d.get("value", 0) % 2:
            raise ValueError("odd")

    now, b = [0.0], Bucket(sign(doc(4)))
    h = hot(b, now, validate=no_odd)
    run(h.current())
    for content in (sign(doc(5, value=1)), sign(doc(5, value=1)), sign(doc(6, value=3)), sign(doc(5, value=1)),
                    sign(doc(6, value=5)), sign(doc(6, value=3))):
        b.content = content
        now[0] += sh.TTL_S + 1
        assert run(h.current())["rev"] == 4
    lines = [x["fields"] for x in said(capsys)]
    assert [(x["rev"], x["sha256"]) for x in lines] == [(5, sha(doc(5, value=1))), (6, sha(doc(6, value=3))),
                                                        (6, sha(doc(6, value=5)))]
    assert all(x["error"].startswith("Refused: the validator refuses") for x in lines)


def test_a_caller_sets_how_often_it_reads():
    now, b = [0.0], Bucket(sign(doc(4)))
    h = hot(b, now, ttl_s=10, retry_s=1)
    run(h.current())
    b.content = sign(doc(5))
    now[0] += 9.9
    assert run(h.current())["rev"] == 4 and b.reads == 1
    b.content = OSError("down")
    now[0] += 0.2
    assert run(h.current())["rev"] == 4 and b.reads == 2
    b.content = sign(doc(5))
    now[0] += 1
    assert run(h.current())["rev"] == 5 and b.reads == 3


def test_a_refusal_says_its_span_and_what_is_kept(capsys):
    now, b = [0.0], Bucket(sign(doc()))
    h = hot(b, now)
    run(h.current())
    b.content = sign(doc(3))
    now[0] += sh.TTL_S + 1
    run(h.current())
    (line,) = said(capsys)
    assert line["span"] == "example" and line["fields"] == {
        "error": "Refused: an older revision: 3, 4 was already used", "keeping_rev": 4, "rev": 3, "sha256": sha(doc(3))}


def test_no_credential_and_no_document_in_the_log(capsys):
    for content in (OSError("AKIAEXAMPLE/20261215 Signature=abc"), b'{"payload": "the-document"',
                    sign(doc(note="the-document"), Ed25519PrivateKey.generate())):
        assert run(hot(Bucket(content)).current()) is None
        out = capsys.readouterr().out
        assert "example_refused" in out
        assert not any(x in out for x in ("AKIAEXAMPLE", "Signature=", "the-document"))


def test_a_document_that_was_used_and_is_gone_is_said(capsys):
    async def used():
        return 5, None

    assert run(hot(Bucket(None), last_used=used).current()) is None
    assert "gone from the source" in said(capsys)[0]["fields"]["error"]
    assert run(hot(Bucket(None)).current()) is None        # never had one: nothing is wrong
    assert said(capsys) == []


def test_the_retry_is_counted_from_the_end_of_a_slow_failure():
    now, b = [0.0], Bucket(sign(doc()))

    def slow(key):
        raw = b(key)
        if b.reads > 1:
            now[0] += 7
            raise OSError("timed out")
        return raw

    h = hot(slow, now)
    run(h.current())
    now[0] += sh.TTL_S + 1
    for _ in range(6):
        assert run(h.current())["rev"] == 4
    assert b.reads == 2


def test_a_caller_that_goes_away_neither_ends_the_read_nor_hides_its_failure(monkeypatch, capsys):
    monkeypatch.setattr(signed_file, "DEADLINE_S", 0.2)

    async def never():
        await asyncio.Event().wait()

    async def go():
        h = hot(Bucket(sign(doc())), last_used=never)
        other = asyncio.create_task(h.current())
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(h.current(), 0.01)
        return await other

    assert run(go()) is None
    assert [x["fields"]["error"] for x in said(capsys)] == ["TimeoutError"]


def test_callers_at_the_same_moment_share_one_read():
    async def many():
        b = Bucket(sign(doc()))
        h = hot(b)
        got = await asyncio.gather(*(h.current() for _ in range(20)))
        return b.reads, {d["rev"] for d in got}

    assert run(many()) == (1, {4})


def test_a_store_that_never_answers_holds_no_caller_past_the_deadline(monkeypatch):
    monkeypatch.setattr(signed_file, "DEADLINE_S", 0.2)
    now, hang, reads = [0.0], threading.Event(), []
    good = {"on": True}

    def read(key):
        reads.append(key)
        if good["on"]:
            return sign(doc(1))
        hang.wait(30)

    f = sh.SignedHotFile(key="k", schema=SCHEMA, keys=KEYS, reader=read, event="e", span="s", clock=lambda: now[0])

    async def callers(n):
        t = time.monotonic()
        docs = await asyncio.gather(*(f.current() for _ in range(n)))
        return time.monotonic() - t, {d["rev"] for d in docs}

    async def go():
        assert (await callers(1))[1] == {1}
        good["on"] = False
        for i in range(MAX_HUNG + 3):
            now[0] += 31
            took, revs = await callers(20)
            assert took < 1 and revs == {1}                             # all wait for one read, and keep the last good document
            assert (await callers(20))[0] < 0.1                         # and none is tried again before RETRY_S
        assert len(reads) == 1 + MAX_HUNG
        hang.set(); good["on"] = True
        while any(t.is_alive() for t in f._source.threads):
            await asyncio.sleep(0.01)
        now[0] += 31
        assert (await callers(1))[1] == {1} and len(reads) == 2 + MAX_HUNG
    asyncio.run(go())


def test_a_stored_revision_that_never_comes_holds_no_caller_either(monkeypatch):
    monkeypatch.setattr(signed_file, "DEADLINE_S", 0.1)

    async def never():
        await asyncio.sleep(60)
    f = sh.SignedHotFile(key="k", schema=SCHEMA, keys=KEYS, reader=lambda k: sign(doc(1)),
                                 event="e", span="s", last_used=never)
    assert asyncio.run(f.current()) is None


def test_a_stored_revision_slow_to_give_up_holds_no_caller_and_is_bounded(monkeypatch):
    monkeypatch.setattr(signed_file, "DEADLINE_S", 0.1)
    now, asked = [0.0], []

    async def go():
        end = asyncio.Event()

        async def slow_to_clean_up():
            asked.append(1)
            try:
                await asyncio.Event().wait()
            finally:
                await end.wait()

        h = hot(Bucket(sign(doc())), now, last_used=slow_to_clean_up)
        for _ in range(MAX_HUNG + 2):
            t = time.monotonic()
            assert await h.current() is None
            assert time.monotonic() - t < 1
            now[0] += sh.RETRY_S + 1
        assert len(asked) == MAX_HUNG
        end.set()
        await asyncio.sleep(0.05)
        assert not h._deadline.left

    run(go())


def test_a_stored_revision_that_comes_late_never_lowers_the_floor(monkeypatch):
    monkeypatch.setattr(signed_file, "DEADLINE_S", 0.1)
    now, b, asked = [0.0], Bucket(sign(doc(8))), []

    async def go():
        late = asyncio.Event()

        async def stored():
            asked.append(1)
            if len(asked) > 1:
                return 5, None
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await late.wait()                  # takes no notice of being cancelled
            return 5, None

        h = hot(b, now, last_used=stored)
        assert await h.current() is None
        now[0] += sh.RETRY_S + 1
        assert (await h.current())["rev"] == 8
        late.set()
        while h._deadline.left:
            await asyncio.sleep(0.01)
        b.content = sign(doc(6))
        now[0] += sh.TTL_S + 1
        assert (await h.current())["rev"] == 8

    run(go())


def test_what_ends_after_it_was_given_up_is_not_reported_by_asyncio(monkeypatch):
    monkeypatch.setattr(signed_file, "DEADLINE_S", 0.05)
    reported, release = [], threading.Event()

    async def go():
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda _, context: reported.append(context))

        async def fails_late():
            try:
                await asyncio.Event().wait()
            finally:
                raise OSError("Signature=abc")

        h = hot(Bucket(sign(doc())), last_used=fails_late)
        assert await h.current() is None
        while h._deadline.left:
            await asyncio.sleep(0.01)
        # and a bucket that answers after its deadline
        g = hot(lambda key: release.wait(5))
        assert await g.current() is None
        release.set()
        while any(t.is_alive() for t in g._source.threads):
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        gc.collect()
        await asyncio.sleep(0)

    run(go())
    assert reported == []


def test_a_long_refusal_is_cut_in_the_log(capsys):
    def validate(d):
        raise ValueError("x" * 5000)

    run(hot(Bucket(sign(doc())), validate=validate).current())
    assert len(said(capsys)[0]["fields"]["error"]) == 300


def test_nothing_reaches_the_caller_neither_a_cancelled_floor_nor_a_broken_log(monkeypatch):
    async def cancelled():
        raise asyncio.CancelledError

    assert run(hot(Bucket(sign(doc())), last_used=cancelled).current()) is None

    def broken(*a, **kw):
        raise BrokenPipeError

    monkeypatch.setattr(refusal_log, "log_event", broken)
    assert run(hot(Bucket(OSError("down"))).current()) is None


def test_one_refusal_in_the_log_does_not_hide_another(capsys):
    now, b = [0.0], Bucket(sign(doc()))
    h = hot(b, now)
    run(h.current())
    for content in (None, sign(doc(5), key_id="other"), sign(doc(3)), None):
        b.content = content
        now[0] += sh.TTL_S + 1
        run(h.current())
    assert [x["fields"]["error"].split(": ")[1] for x in said(capsys)] == [
        "gone from the source", "not a trusted key", "an older revision"]


def test_the_log_does_not_carry_the_caller_that_happened_to_ask(capsys):
    from vexa_meeting_api.machinery.infra import logs as obs

    async def go():
        obs.set_user_id(42)
        await hot(Bucket(OSError("down"))).current()

    run(go())
    assert "user_id" not in said(capsys)[0]


def test_a_hung_read_does_not_hold_up_the_process(monkeypatch):
    monkeypatch.setattr(signed_file, "DEADLINE_S", 0.05)
    release = threading.Event()
    h = hot(lambda key: release.wait(5))
    assert run(h.current()) is None
    assert [t.daemon for t in h._source.threads] == [True]
    release.set()


def test_trusted_keys_come_only_from_a_readable_list():
    def pem(key):
        return key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()

    good = {"id": "k", "ed25519_public_pem": pem(KEY)}
    assert list(sh.trusted_keys(json.dumps([good]), name="KEYS")) == ["k"]
    for bad in (None, "", "x", "{}", json.dumps([good, {"id": "b", "ed25519_public_pem": "nope"}]),
                json.dumps([{"id": "ec", "ed25519_public_pem": pem(generate_private_key(SECP256R1()))}])):
        assert sh.trusted_keys(bad, name="KEYS") == {}
