"""The signed list of the outside: taken when it is right, and everything else leaves the last good one running."""
import base64
import hashlib
import json
import threading
import time
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from vexa_broker.connect import own_app, own_key
from vexa_broker.connections import catalog
from vexa_broker.outside import signed_list
from vexa_broker.outside.sign import draft, main, sign
from vexa_broker.outside.signed_list import CONTEXT, DOCUMENTS, MAX_LIFE, SignedList, of_image
from vexa_broker.settings import Settings, _outside_list_problems
from vexa_broker.store import StoreUnavailable

KEY = Ed25519PrivateKey.generate()
READERS = {"connections": catalog.pins_of, "own_keys": own_key.keys_of, "own_oauth_providers": own_app.providers_of}
HELD = [(catalog, "PINS"), (own_app, "PROVIDERS"), (own_key, "NAMES"), (own_key, "SHAPES"), (own_key, "KNOWN"), (own_key, "REFUSE_DOMAINS")]
NOW = 1_800_000_000
PINS, PROVIDERS, KEYS = "connections", "own_oauth_providers", "own_keys"


def held():
    return [getattr(module, name) for module, name in HELD]


@pytest.fixture(autouse=True)
def the_images_own_after_each():
    before = held()
    yield
    for (module, name), value in zip(HELD, before, strict=True):
        setattr(module, name, value)


def listed(revision, change=lambda d: None, **head):
    read = {**json.loads(draft(revision)), "not_after": NOW + 3600, **head}
    change(read)
    return json.dumps(read).encode()


def off(revision):
    return json.dumps({"contract": "broker_pins.v1", "revision": revision, "not_after": NOW + 3600, "off": True}).encode()


def named(name):
    return lambda d: d[KEYS]["names"].update({"api.example.com": name})


@pytest.fixture
def put(tmp_path):
    def lay(number, raw, signature=None):
        (tmp_path / "current").write_text(f"{number}\n")
        (tmp_path / f"{number}.json").write_bytes(raw)
        (tmp_path / f"{number}.sig").write_bytes(sign(raw, KEY) if signature is None else signature)
    return lay


@pytest.fixture
def broker_of(tmp_path, store):
    def start(source=None, now=NOW, key=KEY, **more):
        for (module, name), value in zip(HELD, start.image, strict=True):       # a process begins with the image's own
            setattr(module, name, value)
        return SignedList(str(source or tmp_path), key.public_key(), store, READERS, now=lambda: start.now or now, **more)
    start.image, start.now = held(), None
    return start


def test_a_list_of_the_image_says_what_the_image_says(put, broker_of):
    before, here = held(), Path(signed_list.__file__).parent
    assert of_image() == {name: json.loads((here / file).read_text(encoding="utf-8")) for name, file in DOCUMENTS.items()}
    put(1, listed(1))
    outside = broker_of()
    outside.refresh()
    assert outside.revision == 1 and held() == before


def test_the_form_is_the_signers(put, broker_of):
    """Ed25519 over the sha256 of the context and the bytes, base64: written out here, not taken from sign.py."""
    raw = listed(5, named("Example"))
    put(5, raw, base64.b64encode(KEY.sign(hashlib.sha256(CONTEXT + raw).digest())))
    outside = broker_of()
    outside.refresh()
    assert outside.revision == 5 and own_key.NAMES["api.example.com"] == "Example"


def test_a_newer_list_runs_without_a_restart_and_after_one(put, broker_of, tmp_path):
    outside = broker_of()
    outside.refresh()
    assert outside.revision == 0                                    # nothing there yet: the image's own
    put(4, listed(4, named("Example")))
    outside.refresh()
    assert outside.revision == 4 and own_key.NAMES["api.example.com"] == "Example"
    again = broker_of(source=tmp_path / "gone")
    assert again.revision == 4 and own_key.NAMES["api.example.com"] == "Example"
    again.refresh()
    assert again.revision == 4


def test_a_list_brings_a_service_whose_customers_have_addresses_of_their_own(put, broker_of):
    """no image is made for it: the entry comes with the list, and goes with the next one"""
    asked = {"provider": "example-crm", "why": "Your calls in your CRM.", "org": "acme.crm.example.com"}
    entry = {"title": "Example CRM", "org": {"ends": [".crm.example.com"]}, "host": "{org}", "scopes": ["api"], "params": {},
             **{k: "https://{org}/oauth2/" + k for k in ("authorize", "token", "revoke")},
             "calls": {"query": {"method": "GET", "path": "/api/records", "reads": "records", "args": {}}}}
    outside = broker_of()
    put(1, listed(1, lambda d: d[PROVIDERS]["providers"].update({"example-crm": entry})))
    outside.refresh()
    assert outside.revision == 1 and own_app.fits(asked) == "" and own_app.provider_of(asked)["token"] == "https://acme.crm.example.com/oauth2/token"
    put(2, listed(2))
    outside.refresh()
    assert outside.revision == 2 and own_app.fits(asked) == "unknown_provider"


def test_off_brings_the_images_own_back_under_a_new_number(put, broker_of):
    before = held()
    put(4, listed(4, named("Example")))
    outside = broker_of()
    outside.refresh()
    put(5, off(5))
    outside.refresh()
    assert outside.revision == 5 and held() == before
    assert broker_of().revision == 5 and held() == before


WRONG = [
    (4, listed(4), b"AAAA"),
    (4, listed(4), b"not base64!"),
    (4, listed(4), sign(listed(4), Ed25519PrivateKey.generate())),
    (4, listed(4), base64.b64encode(KEY.sign(listed(4)))),                               # signed without the context
    (4, listed(4), sign(listed(4) + b" ", KEY)),
    (2, listed(2), None),                                                                # older
    (3, listed(3, named("Other")), None),                                                # the number that runs
    (4, listed(5), None),                                                                # another number than its name
    (4, listed(4, not_after=NOW), None),                                                 # ended
    (4, listed(4, not_after=NOW + MAX_LIFE + 1), None),
    (4, listed(4, not_after="later"), None),
    (4, listed(4, contract="outside-list.v1"), None),
    (4, listed(4, more=1), None),
    (4, listed(4, off=True), None),
    (4, listed(4).replace(b'"revision": 4', b'"revision": 4, "revision": 4', 1), None),
    (4, listed(4, lambda d: d.pop(PINS)), None),
    (4, listed(4, lambda d: d[PINS].update(contract="other")), None),
    (4, listed(4, lambda d: d[PINS]["connections"].update({"another": None})), None),
    (4, listed(4, lambda d: d[PROVIDERS]["providers"].update({"another": None})), None),
    (4, listed(4, lambda d: d[KEYS]["hosts"].update({"api.example.com": {"read_scopes": "all"}})), None),
    (4, listed(4, lambda d: d[KEYS]["key_shapes"].update({"xx_": "api.example.com"})), None),
    (4, b"[" * 200_000, None),
    (4, b"a" * (1024 * 1024 + 1), None),
    # what the image allows stays as it is
    (4, listed(4, lambda d: d[PINS]["connections"].pop(next(iter(d[PINS]["connections"])))), None),
    (4, listed(4, lambda d: next(iter(d[PINS]["connections"].values())).update(host="another.example.com")), None),
    (4, listed(4, lambda d: d[PROVIDERS]["providers"].pop(next(iter(d[PROVIDERS]["providers"])))), None),
    (4, listed(4, lambda d: d[KEYS]["names"].pop(next(iter(d[KEYS]["names"])))), None),
    (4, listed(4, lambda d: d[KEYS]["refuse_domains"].pop()), None),
]


@pytest.mark.parametrize("number, raw, signature", WRONG, ids=range(len(WRONG)))
def test_a_wrong_list_leaves_the_last_good_one(put, broker_of, number, raw, signature):
    put(3, listed(3, named("Example")))
    outside = broker_of()
    outside.refresh()
    before = held()
    put(number, raw, signature)
    outside.refresh()
    assert outside.revision == 3 and all(a is b for a, b in zip(held(), before, strict=True))
    assert broker_of().revision == 3 and own_key.NAMES["api.example.com"] == "Example"


@pytest.mark.parametrize("current", ["", "0", "-1", "../4", "4\n5", "9" * 12])
def test_a_current_that_is_no_number_is_not_followed(put, broker_of, tmp_path, current):
    put(4, listed(4))
    (tmp_path / "current").write_text(current)
    outside = broker_of()
    outside.refresh()
    assert outside.revision == 0


def test_a_list_that_ended_goes_on_running_and_says_so(put, broker_of, tmp_path):
    put(4, listed(4, named("Example")))
    outside = broker_of()
    outside.refresh()
    assert not outside.stale()
    broker_of.now = NOW + 7200
    outside.refresh()
    assert outside.revision == 4 and outside.stale() and own_key.NAMES["api.example.com"] == "Example"
    again = broker_of(source=tmp_path / "gone")
    assert again.revision == 4 and again.stale() and own_key.NAMES["api.example.com"] == "Example"
    put(5, listed(5, named("Newer"), not_after=NOW + 9000))
    again.source = str(tmp_path)
    again.refresh()
    assert again.revision == 5 and not again.stale()


def test_what_was_kept_and_no_longer_fits_leaves_the_images_own_and_its_number(put, broker_of):
    put(4, listed(4, named("Example")))
    broker_of().refresh()
    theirs = Ed25519PrivateKey.generate()
    another = broker_of(key=theirs)
    assert another.revision == 0 and "api.example.com" not in own_key.NAMES      # what runs is the image's own
    for number, runs in ((3, 0), (4, 0), (5, 5)):                                # and nothing up to the kept number is taken
        raw = listed(number, named("Example"))
        put(number, raw, sign(raw, theirs))
        another.refresh()
        assert another.revision == runs


def test_a_list_another_process_kept_that_does_not_fit_here_is_not_said_to_run(put, broker_of):
    first, theirs = broker_of(), Ed25519PrivateKey.generate()
    put(1, listed(1, named("Example")))
    first.refresh()
    second = broker_of(key=theirs)
    raw = listed(5, named("Other"))
    put(5, raw, sign(raw, theirs))
    second.refresh()
    assert second.revision == 5
    put(4, listed(4, named("Third")))
    first.refresh()
    assert first.revision == 1                        # still what it runs, and 4 is not above the one that was kept
    put(6, listed(6, named("Fourth")))
    first.refresh()
    assert first.revision == 6 and own_key.NAMES["api.example.com"] == "Fourth"


def test_an_older_kept_list_does_not_replace_the_one_that_runs(put, broker_of, store):
    outside = broker_of()
    put(5, listed(5, named("Five")))
    outside.refresh()
    older = store.get(signed_list.KEPT)
    put(6, listed(6, named("Six")))
    outside.refresh()
    store.put(signed_list.KEPT, older.data, cas=store.get(signed_list.KEPT).version)       # the store was put back
    put(7, listed(7, named("Seven"), not_after=NOW - 1))                                   # looked at, and not taken
    outside.refresh()
    assert outside.revision == 6 and own_key.NAMES["api.example.com"] == "Six"


def test_a_kept_record_of_another_shape_is_said_and_not_run(put, broker_of, store):
    store.put(signed_list.KEPT, {"revision": 3, "raw": 7, "sig": 7}, cas=0)
    outside = broker_of()
    assert outside.revision == 0
    put(4, listed(4))
    outside.refresh()
    assert outside.revision == 4


def test_a_list_that_cannot_be_kept_does_not_run(put, broker_of, store, monkeypatch):
    put(4, listed(4, named("Example")))
    outside = broker_of()

    def down(*a, **k):
        raise StoreUnavailable("transport")
    monkeypatch.setattr(store, "put", down)
    outside.refresh()
    assert outside.revision == 0 and "api.example.com" not in own_key.NAMES
    monkeypatch.undo()
    outside.refresh()
    assert outside.revision == 4


def test_a_store_that_does_not_answer_stops_the_start(broker_of, store, monkeypatch):
    def down(*a, **k):
        raise StoreUnavailable("transport")
    monkeypatch.setattr(store, "get", down)
    with pytest.raises(StoreUnavailable):
        broker_of()


def _served(answers):
    return httpx.MockTransport(lambda request: answers(request.url.path.rsplit("/", 1)[1]))


WEB = "https://lists.example/outside/"


def test_over_https_and_when_the_network_is_gone(broker_of):
    raw = listed(5, named("Example"))
    files = {"current": b"5", "5.json": raw, "5.sig": sign(raw, KEY)}
    outside = broker_of(source=WEB, transport=_served(lambda n: httpx.Response(200, content=files[n])))
    outside.refresh()
    assert outside.revision == 5

    def no_network(name):
        raise httpx.ConnectError("none")
    for answers in (no_network, lambda n: httpx.Response(302, headers={"Location": "https://other.example/"}),
                    lambda n: httpx.Response(404), lambda n: httpx.Response(200, content=b"6" * (1024 * 1024 + 1))):
        outside._transport = _served(answers)
        outside.refresh()
        assert outside.revision == 5 and own_key.NAMES["api.example.com"] == "Example"


def test_a_source_that_drips_does_not_hold_the_broker(broker_of, monkeypatch):
    clock = iter(range(0, 10_000, 5))
    monkeypatch.setattr(signed_list.time, "monotonic", lambda: next(clock))
    sent = []

    class Drip(httpx.SyncByteStream):
        def __iter__(self):
            for _ in range(1000):
                sent.append(1)
                yield b" "

    outside = broker_of(source=WEB, transport=httpx.MockTransport(lambda request: httpx.Response(200, stream=Drip())))
    outside.refresh()
    assert outside.revision == 0 and len(sent) < 10


def test_a_source_that_drips_its_headers_does_not_hold_the_broker(broker_of, monkeypatch):
    monkeypatch.setattr(signed_list, "MAX_SECONDS", 0.2)
    let_go, asked = threading.Event(), []

    def answers(request):
        asked.append(1)
        let_go.wait(20)
        return httpx.Response(404)

    outside = broker_of(source=WEB, transport=httpx.MockTransport(answers))
    began = time.monotonic()
    outside.refresh()
    outside.refresh()                                 # the first read still hangs: no second one is started
    assert time.monotonic() - began < 5 and len(asked) == 1 and outside.revision == 0
    let_go.set()
    outside._reading.join(5)
    outside.refresh()
    assert len(asked) == 2


def test_a_connection_that_opens_after_its_time_is_given_up(broker_of, monkeypatch):
    monkeypatch.setattr(signed_list, "MAX_SECONDS", 0.2)
    sent = []

    def answers(request):
        time.sleep(0.4)                               # the connection opens late, and the client was closed meanwhile
        request.extensions["trace"]("connection.connect_tcp.complete", {})
        sent.append(1)
        return httpx.Response(404)

    outside = broker_of(source=WEB, transport=httpx.MockTransport(answers))
    outside.refresh()
    outside._reading.join(5)
    assert not outside._reading.is_alive() and sent == [] and outside.revision == 0


def _public(tmp_path, key=KEY):
    path = tmp_path / "key.pem"
    path.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    return str(path)


def _problems(source, key, **env):
    return _outside_list_problems(Settings(state_dir=Path("/state"), key_files={}, outside_list=source, outside_list_key_file=key), env)


def test_the_settings_that_stop_a_boot(tmp_path):
    key = _public(tmp_path)
    assert _problems("", "") == [] and _problems("/lists", key) == [] and _problems("https://lists.example/a", key) == []
    for source, k, env in (("/lists", "", {}), ("", key, {}), ("lists", key, {}), ("http://lists.example/a", key, {}),
                           ("https://a:b@lists.example/a", key, {}), ("https://lists.example/a?b=1", key, {}),
                           ("/lists", str(tmp_path / "none"), {}), ("/lists", __file__, {}),
                           ("/lists", key, {"VEXA_CONNECTIONS_PINS_FILE": "/pins"}), ("/lists", key, {"VEXA_CONNECTIONS_ROUTES": "bots"})):
        assert len(_problems(source, k, **env)) == 1, (source, k, env)


def test_the_command_drafts_and_signs(broker_of, tmp_path, capsysbinary, monkeypatch):
    assert main(["draft", "7"]) == 0
    draft_file, pem, out = tmp_path / "list.json", tmp_path / "private.pem", tmp_path / "out"
    draft_file.write_bytes(capsysbinary.readouterr().out)
    pem.write_bytes(KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    assert main(["sign", str(draft_file), str(pem), str(out)]) == 0
    import time
    outside = broker_of(source=out, now=time.time())
    outside.refresh()
    assert outside.revision == 7
    assert main([]) == 2


def test_a_write_whose_answer_was_lost_stops_no_later_list(broker_of, put, store, monkeypatch):
    running, real = broker_of(), store.put

    def lost_answer(*a, **k):
        real(*a, **k)
        raise StoreUnavailable("transport")
    monkeypatch.setattr(store, "put", lost_answer)
    put(1, listed(1, named("Example")))
    running.refresh()
    assert running.revision == 0                      # not known to be kept: not run yet
    monkeypatch.setattr(store, "put", real)
    running.refresh()
    assert running.revision == 1 and own_key.NAMES["api.example.com"] == "Example"
    put(2, off(2))
    running.refresh()
    assert running.revision == 2 and "api.example.com" not in own_key.NAMES


def test_a_list_another_process_kept_stops_no_newer_one(broker_of, put):
    first, second = broker_of(), broker_of()
    put(1, listed(1, named("Example")))
    first.refresh()
    put(2, listed(2, named("Other")))
    second.refresh()
    assert second.revision == 2 and own_key.NAMES["api.example.com"] == "Other"
    put(3, off(3))
    first.refresh()
    assert first.revision == 3
