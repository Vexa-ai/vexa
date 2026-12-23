"""chart_test · what the chart renders, read with `helm template`: no cluster, no image.

    python3 deploy/test/chart_test.py        needs helm on the PATH
"""
import os
import subprocess
import unittest

CHART = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "chart")
DIGEST = "sha256:" + "0" * 64
OPERATOR = "11111111-1111-4111-8111-111111111111"
BASE = {
    "fullname": "brain", "image.digest": DIGEST, "api.panelOrigin": "https://brain.example.com", "secrets.appDsn.name": "app",
    "secrets.migrateDsn.name": "owner", "secrets.signerPub.name": "signer", "migrate.firstAdmin": OPERATOR,
    "networkPolicy.enabled": "true", "networkPolicy.dbCidr": "10.0.0.1/32"}
BROKER = {
    "googleSignin.enabled": "true", "googleSignin.clientId": "client", "googleSignin.allow": "ann@example.com",
    "googleSignin.hd": "example.com", "googleSignin.epoch": "1", "googleSignin.clientSecret.name": "google",
    "googleSignin.sessionKey.name": "session", "broker.enabled": "true", "broker.image.repository": "broker",
    "broker.image.digest": DIGEST, "broker.keysSecretName": "keys", "broker.storeSecretName": "store"}
GATEWAY = {
    "broker.internalGateway.url": "http://gateway.vexa.svc.cluster.local:8056", "broker.internalGateway.namespace": "vexa",
    "broker.internalGateway.podLabels.app": "gateway", "broker.internalGateway.podPort": "8056"}


def render(*layers, upgrade=False, only=None):
    """(what helm printed, whether it rendered)"""
    values = {k: v for layer in layers for k, v in layer.items()}     # a later layer wins; None leaves the value unset
    sets = [x for k, v in values.items() if v is not None for x in ("--set", "%s=%s" % (k, v.replace(",", "\\,")))]
    done = subprocess.run(["helm", "template", "brain", CHART, *sets, *(["--is-upgrade"] if upgrade else []),
                           *(["--show-only", "templates/" + only] if only else [])], capture_output=True, text=True)
    return done.stdout + done.stderr, done.returncode == 0


class InternalGateway(unittest.TestCase):
    def test_off_by_default(self):
        out, ok = render(BASE, BROKER)
        self.assertTrue(ok, out)
        self.assertNotIn("INTERNAL_GATEWAY", out)

    def test_on_it_names_the_gateway_and_opens_its_pods_alone(self):
        without, _ = render(BASE, BROKER, only="broker.yaml")
        out, ok = render(BASE, BROKER, GATEWAY, only="broker.yaml")
        self.assertTrue(ok, out)
        added = [line for line in out.splitlines() if line not in without.splitlines() and not line.strip().startswith("#")]
        self.assertEqual(len(added), 3, added)
        self.assertIn('VEXA_CONNECTIONS_INTERNAL_GATEWAY, value: "http://gateway.vexa.svc.cluster.local:8056"', out)

    def test_an_address_with_a_path_or_without_its_pods_stops_the_render(self):
        for change in ({"broker.internalGateway.url": "http://gateway/x"}, {"broker.internalGateway.podPort": None},
                       {"broker.internalGateway.namespace": None}, {"broker.internalGateway.podLabels.app": None}):
            out, ok = render(BASE, BROKER, GATEWAY, change)
            self.assertFalse(ok, change)
            self.assertIn("broker.internalGateway", out)


class FirstInstall(unittest.TestCase):
    NEW = {"migrate.firstAdmin": None, "migrate.firstOperatorEmail": "ann@example.com"}

    def test_it_needs_an_address_and_no_id(self):
        out, ok = render(BASE, self.NEW)
        self.assertTrue(ok, out)
        self.assertIn('FIRST_OPERATOR_EMAIL, value: "ann@example.com"', out)
        self.assertNotIn("BRAIN_OPERATOR", out)

    def test_the_operator_is_named_once_it_exists(self):
        for name in ("api.operator", "migrate.firstAdmin"):
            out, ok = render(BASE, self.NEW, {name: OPERATOR, "worker.enabled": "true", "secrets.workerToken.name": "worker"}, upgrade=True)
            self.assertTrue(ok, out)
            self.assertEqual(out.count('BRAIN_OPERATOR, value: "%s"' % OPERATOR), 2, name)
        out, ok = render(BASE, self.NEW, {"migrate.enabled": "false"})
        self.assertFalse(ok)
        self.assertIn("api.operator", out)

    def test_migrate_is_a_hook_by_default(self):
        out, ok = render(BASE, self.NEW, only="migrate.yaml")
        self.assertTrue(ok, out)
        self.assertIn("helm.sh/hook: pre-install,pre-upgrade", out)
        self.assertIn("backoffLimit: 0", out)

    def test_without_the_hook_only_the_first_install_is_part_of_the_release(self):
        off = {"migrate.hook": "false"}
        first, ok = render(BASE, self.NEW, off, only="migrate.yaml")
        self.assertTrue(ok, first)
        self.assertNotIn("helm.sh/hook", first)
        self.assertIn("name: brain-migrate-install", first)
        self.assertIn("backoffLimit: 6", first)
        later, ok = render(BASE, self.NEW, off, upgrade=True, only="migrate.yaml")
        self.assertTrue(ok, later)
        self.assertIn("helm.sh/hook: pre-install,pre-upgrade", later)
        self.assertIn("name: brain-migrate\n", later)


if __name__ == "__main__":
    unittest.main()
