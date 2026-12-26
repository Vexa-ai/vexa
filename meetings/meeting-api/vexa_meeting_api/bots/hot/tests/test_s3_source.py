"""bot_hot.s3_source.S3Source: a fake S3 client, and botocore's own client, which never sends a request.

What needs botocore (the production group, the image) is skipped in the dev-only environment.
"""
from __future__ import annotations

import importlib.util
import io
import os
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from vexa_meeting_api.bots.hot import source as port
from vexa_meeting_api.bots.hot import s3_source as src
from vexa_meeting_api.bots.hot.s3_source import LINK_TTL_S, HotSourceError, S3Source

SPEC = "s3"
needs_botocore = unittest.skipUnless(importlib.util.find_spec("botocore"), "botocore is in the production group")


class ClientError(Exception):
    """The part of botocore's ClientError the source reads."""

    def __init__(self, response, operation):
        super().__init__(f"{operation}: {response}")
        self.response = response


class EndpointConnectionError(Exception):
    def __init__(self, *, endpoint_url):
        super().__init__(f"Could not connect to the endpoint URL: {endpoint_url}")


AK = "not-a-real-access-key-id"
SK = "not-a-real-secret-key"
BUNDLE = "bundles/" + "a" * 64 + ".js"
ENV = {"BOT_HOT_BUCKET": "hot-bucket", "BOT_HOT_S3_ACCESS_KEY": AK, "BOT_HOT_S3_SECRET_KEY": SK,
       "BOT_HOT_S3_ENDPOINT": "http://minio.internal:9000", "BOT_HOT_S3_BOT_ENDPOINT": "https://objects.example.test"}


class FakeS3:
    def __init__(self, objects=None, fail=None):
        self.objects = objects or {}
        self.fail = fail
        self.calls = []

    def get_object(self, *, Bucket, Key):
        self.calls.append(("get_object", Bucket, Key))
        if self.fail is not None:
            raise self.fail
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": f"no {Key}"}}, "GetObject")
        return {"Body": io.BytesIO(self.objects[Key])}

    def generate_presigned_url(self, op, *, Params, ExpiresIn):
        self.calls.append((op, Params["Bucket"], Params["Key"], ExpiresIn))
        if self.fail is not None:
            raise self.fail
        return f"https://signed.example.test/{Params['Bucket']}/{Params['Key']}?X-Amz-Credential={AK}&X-Amz-Signature=s"


class Factory:
    def __init__(self, client):
        self.client = client
        self.made = []

    def __call__(self, **kw):
        self.made.append(kw)
        return self.client


def make(objects=None, fail=None, env=None):
    fake = FakeS3(objects, fail)
    factory = Factory(fake)
    return S3Source(dict(ENV if env is None else env), client_factory=factory), fake, factory


def assert_clean(tc: unittest.TestCase, text: str):
    for secret in (AK, SK, "X-Amz-Signature", "minio.internal", "objects.example.test", "signed.example.test",
                   "rollout.json", BUNDLE, "hot-bucket"):
        tc.assertNotIn(secret, text)


class StartTests(unittest.TestCase):
    def test_refuses_without_each_explicit_setting(self):
        for missing in ("BOT_HOT_BUCKET", "BOT_HOT_S3_ACCESS_KEY", "BOT_HOT_S3_SECRET_KEY"):
            env = {k: v for k, v in ENV.items() if k != missing}
            with self.subTest(missing=missing), self.assertRaises(HotSourceError) as cm:
                S3Source(env, client_factory=Factory(FakeS3()))
            self.assertIn(missing, str(cm.exception))
            assert_clean(self, str(cm.exception))

    def test_blank_values_count_as_missing(self):
        env = dict(ENV, BOT_HOT_S3_SECRET_KEY="   ")
        with self.assertRaises(HotSourceError):
            S3Source(env, client_factory=Factory(FakeS3()))

    def test_ambient_aws_credentials_do_not_stand_in(self):
        ambient = {"AWS_ACCESS_KEY_ID": "not-a-real-ambient-key-id", "AWS_SECRET_ACCESS_KEY": "ambient", "AWS_PROFILE": "default",
                   "BOT_HOT_BUCKET": "hot-bucket"}
        with mock.patch.dict(os.environ, ambient, clear=True), self.assertRaises(HotSourceError):
            S3Source()

    def test_reads_os_environ_by_default_and_makes_no_client_at_start(self):
        fake = FakeS3()
        factory = Factory(fake)
        with mock.patch.dict(os.environ, ENV, clear=True):
            s = S3Source(client_factory=factory)
        self.assertEqual(factory.made, [])
        self.assertEqual(s.bucket, "hot-bucket")

    def test_repr_carries_no_credential(self):
        s, _, _ = make()
        self.assertNotIn(AK, repr(s))
        self.assertNotIn(SK, repr(s))

    @needs_botocore
    def test_loads_through_the_port(self):
        with mock.patch.dict(os.environ, {**ENV, port.ENV_SOURCE: SPEC}, clear=True):
            self.assertIsInstance(port.load_source(), S3Source)

    @needs_botocore
    def test_its_full_path_loads_it_too(self):
        path = "vexa_meeting_api.bots.hot.s3_source:S3Source"
        with mock.patch.dict(os.environ, {**ENV, port.ENV_SOURCE: path}, clear=True):
            self.assertIsInstance(port.load_source(), S3Source)

    def test_a_path_that_does_not_exist_stops_the_start(self):
        path = "meeting_api.bot_hot.s3_source:S3Source"
        with mock.patch.dict(os.environ, {**ENV, port.ENV_SOURCE: path}, clear=True), self.assertRaises(ImportError):
            port.load_source()

    def test_named_without_its_settings_stops_the_start(self):
        with mock.patch.dict(os.environ, {port.ENV_SOURCE: SPEC}, clear=True), self.assertRaises(HotSourceError):
            port.load_source()

    def test_a_botocore_it_cannot_use_stops_the_start(self):
        with mock.patch.object(src, "_isolated_session", side_effect=ImportError("moved")), self.assertRaises(ImportError):
            S3Source(dict(ENV))

    @needs_botocore
    def test_a_proxy_of_the_environment_is_used_except_for_the_hosts_it_leaves_out(self):
        url = "https://store.example.test"
        for more, proxy in (({}, "http://proxy.example.test:3128"), ({"NO_PROXY": "store.example.test"}, None)):
            env = {"HTTPS_PROXY": "http://proxy.example.test:3128", **more}
            with mock.patch.dict(os.environ, env, clear=True):
                client = src.s3_client(endpoint_url=url, access_key=AK, secret_key=SK, region="us-east-1")
            self.assertEqual(client._endpoint.http_session._proxy_config.proxy_url_for(url), proxy, more)


class ReadTests(unittest.TestCase):
    def test_reads_rollout_with_the_explicit_keys_and_meeting_api_endpoint(self):
        s, fake, factory = make({"rollout.json": b"{}"})
        self.assertEqual(s.read("rollout.json"), b"{}")
        self.assertEqual(fake.calls, [("get_object", "hot-bucket", "rollout.json")])
        self.assertEqual(factory.made, [{"endpoint_url": "http://minio.internal:9000", "access_key": AK,
                                         "secret_key": SK, "region": "us-east-1"}])

    def test_a_bundle_key_is_readable(self):
        s, _, _ = make({BUNDLE: b"x"})
        self.assertEqual(s.read(BUNDLE), b"x")

    def test_missing_object_is_none(self):
        s, _, _ = make({})
        self.assertIsNone(s.read("rollout.json"))

    def test_reads_at_most_one_byte_over_the_cap(self):
        s, _, _ = make({"rollout.json": b"z" * (src.MAX_BYTES + 50)})
        self.assertEqual(len(s.read("rollout.json")), src.MAX_BYTES + 1)

    def test_refuses_keys_outside_the_allowed_prefixes_before_any_request(self):
        bad = ["", "rollout.json.bak", "/rollout.json", "secrets/key", "bundles", "bundles/", "bundles/../x",
               "bundles/./x", "bundles//x", "bundles/x?y", "bundles/x\\y", "bundles/x y", "bundles/x/", "Bundles/x",
               "x/bundles/y", "bundles/x%2f..", "bundles/x\n", None, 7, b"rollout.json"]
        s, fake, factory = make({"rollout.json": b"{}"})
        for key in bad:
            with self.subTest(key=key), self.assertRaises(HotSourceError) as cm:
                s.read(key)
            assert_clean(self, str(cm.exception))
        self.assertEqual(fake.calls, [])
        self.assertEqual(factory.made, [])

    def test_errors_name_only_the_failure_class(self):
        failures = [
            ClientError({"Error": {"Code": "AccessDenied", "Message": f"{AK} denied on hot-bucket/rollout.json"}},
                        "GetObject"),
            EndpointConnectionError(endpoint_url="http://minio.internal:9000/hot-bucket/rollout.json"),
            RuntimeError(f"boom {SK} https://signed.example.test/x?X-Amz-Signature=1"),
        ]
        for fail in failures:
            s, _, _ = make({"rollout.json": b"{}"}, fail=fail)
            with self.subTest(fail=type(fail).__name__), self.assertRaises(HotSourceError) as cm:
                s.read("rollout.json")
            msg = str(cm.exception)
            assert_clean(self, msg)
            self.assertIsNone(cm.exception.__cause__)
            self.assertTrue(cm.exception.__suppress_context__)

    def test_access_denied_code_is_reported(self):
        fail = ClientError({"Error": {"Code": "AccessDenied", "Message": "nope"}}, "GetObject")
        s, _, _ = make({}, fail=fail)
        with self.assertRaises(HotSourceError) as cm:
            s.read("rollout.json")
        self.assertEqual(str(cm.exception), "S3 read failed: AccessDenied")

    def test_hostile_error_code_is_reduced(self):
        fail = ClientError({"Error": {"Code": f"Bad {SK}/x?y", "Message": ""}}, "GetObject")
        s, _, _ = make({}, fail=fail)
        with self.assertRaises(HotSourceError) as cm:
            s.read("rollout.json")
        self.assertNotIn("/", str(cm.exception).split(": ", 1)[1])
        self.assertLessEqual(len(str(cm.exception)), len("S3 read failed: ") + 64)


class LinkTests(unittest.TestCase):
    def test_links_only_bundles_with_the_short_ttl_and_the_bots_endpoint(self):
        s, fake, factory = make()
        url = s.link(BUNDLE)
        self.assertTrue(url.startswith("https://signed.example.test/"))
        self.assertEqual(fake.calls, [("get_object", "hot-bucket", BUNDLE, LINK_TTL_S)])
        self.assertEqual(factory.made[0]["endpoint_url"], "https://objects.example.test")
        self.assertEqual(LINK_TTL_S, 300)

    def test_bot_endpoint_defaults_to_meeting_api_endpoint(self):
        env = {k: v for k, v in ENV.items() if k != "BOT_HOT_S3_BOT_ENDPOINT"}
        s, _, factory = make(env=env)
        s.link(BUNDLE)
        self.assertEqual(factory.made[0]["endpoint_url"], "http://minio.internal:9000")

    def test_refuses_anything_outside_bundles(self):
        s, fake, _ = make()
        for key in ("rollout.json", "keys.json", "bundles/", "bundles/../rollout.json", "other/" + "a" * 64 + ".js",
                    "", None):
            with self.subTest(key=key), self.assertRaises(HotSourceError) as cm:
                s.link(key)
            assert_clean(self, str(cm.exception))
        self.assertEqual(fake.calls, [])

    def test_link_errors_name_only_the_failure_class(self):
        s, _, _ = make(fail=RuntimeError(f"{AK} {SK} https://signed.example.test/?X-Amz-Signature=1"))
        with self.assertRaises(HotSourceError) as cm:
            s.link(BUNDLE)
        assert_clean(self, str(cm.exception))
        self.assertEqual(str(cm.exception), "S3 link failed: RuntimeError")


@needs_botocore
class RealClientOfflineTests(unittest.TestCase):
    """botocore's own client, built and presigning only: presigning makes no request."""

    HOSTILE_ENV = {"AWS_ACCESS_KEY_ID": "not-a-real-ambient-key-id", "AWS_SECRET_ACCESS_KEY": "ambient-secret",
                   "AWS_SESSION_TOKEN": "ambient-token", "AWS_ENDPOINT_URL": "https://attacker.example.test",
                   "AWS_ENDPOINT_URL_S3": "https://attacker.example.test", "AWS_PROFILE": "nonexistent-profile",
                   "AWS_CONFIG_FILE": "/nonexistent", "AWS_SHARED_CREDENTIALS_FILE": "/nonexistent",
                   "AWS_EC2_METADATA_DISABLED": "true"}

    def test_client_holds_only_the_explicit_keys(self):
        with mock.patch.dict(os.environ, self.HOSTILE_ENV, clear=True):
            client = src.s3_client(endpoint_url="http://minio.internal:9000", access_key=AK, secret_key=SK,
                                   region="us-east-1")
            creds = client._request_signer._credentials.get_frozen_credentials()
        self.assertEqual((creds.access_key, creds.secret_key, creds.token), (AK, SK, None))

    def test_presigned_link_is_get_only_short_and_on_the_named_endpoint(self):
        with mock.patch.dict(os.environ, self.HOSTILE_ENV, clear=True):
            s = S3Source(dict(ENV))
            url = s.link(BUNDLE)
        parts = urlsplit(url)
        q = parse_qs(parts.query)
        self.assertEqual(f"{parts.scheme}://{parts.netloc}", "https://objects.example.test")
        self.assertEqual(parts.path, f"/hot-bucket/{BUNDLE}")
        self.assertEqual(q["X-Amz-Expires"], [str(LINK_TTL_S)])
        self.assertTrue(q["X-Amz-Credential"][0].startswith(AK + "/"))
        self.assertNotIn("X-Amz-Security-Token", q)
        self.assertNotIn(SK, url)

    def test_ambient_endpoint_does_not_redirect_when_none_is_named(self):
        env = {k: v for k, v in ENV.items() if k not in ("BOT_HOT_S3_ENDPOINT", "BOT_HOT_S3_BOT_ENDPOINT")}
        with mock.patch.dict(os.environ, self.HOSTILE_ENV, clear=True):
            url = S3Source(env).link(BUNDLE)
        self.assertNotIn("attacker", url)
        self.assertTrue(urlsplit(url).netloc.endswith("amazonaws.com"))
