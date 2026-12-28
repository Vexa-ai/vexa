"""rendered_chart · what the chart renders, read with `helm template`: no cluster, no image.

    python3 shared/deploy/proofs/rendered_chart.py        needs helm on the PATH
"""
import json
import os
import re
import subprocess
import tempfile
import unittest

CHART = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "helm", "charts", "brain")
DIGEST = "sha256:" + "0" * 64
OPERATOR = "11111111-1111-4111-8111-111111111111"
BASE = {
    "fullname": "brain", "image.digest": DIGEST, "api.panelOrigin": "https://brain.example.com", "secrets.appDsn.name": "app",
    "secrets.migrateDsn.name": "owner", "secrets.signerPub.name": "signer", "secrets.cursorKey.name": "cursor", "migrate.firstAdmin": OPERATOR,
    "networkPolicy.enabled": "true", "networkPolicy.dbCidr": "10.0.0.1/32"}
BROKER = {
    "googleSignin.enabled": "true", "googleSignin.clientId": "client", "googleSignin.allow": "ann@example.com",
    "googleSignin.hd": "example.com", "googleSignin.epoch": "1", "googleSignin.clientSecret.name": "google",
    "googleSignin.sessionKey.name": "session", "broker.enabled": "true", "broker.image.repository": "broker",
    "broker.image.digest": DIGEST, "broker.keysSecretName": "keys", "broker.storeSecretName": "store"}
GATEWAY = {
    "broker.internalGateway.url": "http://gateway.vexa.svc.cluster.local:8056", "broker.internalGateway.namespace": "vexa",
    "broker.internalGateway.podLabels.app": "gateway", "broker.internalGateway.podPort": "8056"}


def render(*layers, upgrade=False, only=None, files=()):
    """(what helm printed, whether it rendered)"""
    values = {k: v for layer in layers for k, v in layer.items()}     # a later layer wins; None leaves the value unset
    sets = [x for k, v in values.items() if v is not None for x in
            (("--set-json", "%s=%s" % (k, json.dumps(v))) if v.startswith("{") else ("--set", "%s=%s" % (k, v.replace(",", "\\,"))))]
    done = subprocess.run(["helm", "template", "brain", CHART, *[x for f in files for x in ("-f", f)], *sets, *(["--is-upgrade"] if upgrade else []),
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


class BotAccounts(unittest.TestCase):
    KEPT = {"broker.botAccounts.keySecret.name": "bots", "broker.botAccounts.from[0].podSelector.matchLabels.app": "meeting-api"}

    def test_off_by_default(self):
        out, ok = render(BASE, BROKER, only="broker.yaml")
        self.assertTrue(ok, out)
        self.assertNotIn("bots", out.lower())

    def test_on_it_mounts_the_key_and_admits_the_named_pods(self):
        without, _ = render(BASE, BROKER, only="broker.yaml")
        out, ok = render(BASE, BROKER, self.KEPT, only="broker.yaml")
        self.assertTrue(ok, out)
        before = without.splitlines()
        added = [line.strip() for line in out.splitlines() if line not in before and not line.strip().startswith("#")]
        self.assertCountEqual(added, [        # Helm's versions print a file's objects in different orders
            "- {name: VEXA_CONNECTIONS_BOTS_KEY_FILE, value: /bots-key/bots.key}",
            "- {name: bots-key, mountPath: /bots-key, readOnly: true}",
            '- {name: bots-key, secret: {secretName: "bots", items: [{key: "bots.key", path: bots.key}]}}',
            "- podSelector:", "matchLabels:", "app: meeting-api"])

    def test_a_key_nobody_may_use_stops_the_render(self):
        out, ok = render(BASE, BROKER, {"broker.botAccounts.keySecret.name": "bots"})
        self.assertFalse(ok)
        self.assertIn("broker.botAccounts.from", out)


class OutsideList(unittest.TestCase):
    LIST = {"broker.outsideList": "https://lists.example/outside/"}
    OWN_KEY = {"broker.outsideListKeyConfigMap": "outside-key"}

    def test_off_by_default(self):
        out, ok = render(BASE, BROKER, only="broker.yaml")
        self.assertTrue(ok, out)
        self.assertNotIn("OUTSIDE_LIST", out)

    def test_on_it_names_the_address_and_mounts_a_key_of_ones_own(self):
        address = '{name: VEXA_CONNECTIONS_OUTSIDE_LIST, value: "https://lists.example/outside/"}'
        key = ("{name: VEXA_CONNECTIONS_OUTSIDE_LIST_KEY_FILE, value: /outside-list-key/key.pem}",
               '{name: outside-list-key, configMap: {name: "outside-key"}}')
        out, ok = render(BASE, BROKER, self.LIST, only="broker.yaml")
        self.assertTrue(ok, out)
        self.assertIn(address, out)
        self.assertNotIn("outside-list-key", out)
        out, ok = render(BASE, BROKER, self.LIST, self.OWN_KEY, only="broker.yaml")
        self.assertTrue(ok, out)
        for line in (address, *key):
            self.assertIn(line, out)

    def test_what_cannot_run_stops_the_render(self):
        for wrong in ({**self.LIST, "broker.connectionPinsJson": '{"contract":"connection_pins.v1","connections":{}}'},
                      {"broker.outsideList": "http://lists.example/"}, self.OWN_KEY):
            out, ok = render(BASE, BROKER, wrong)
            self.assertFalse(ok)
            self.assertIn("broker.outsideList", out)


class Edge(unittest.TestCase):
    """Its rules are the files of brain/edge, whose own tests say who answers what."""
    ON = {"edge.enabled": "true", "edge.host": "brain.example.com", "edge.image.repository": "edge", "edge.image.digest": DIGEST}
    FILES = ("Caddyfile", "hosts/brain.caddy", "hosts/confirm.caddy", "hosts/published.caddy", "hosts/pages.caddy")

    def test_it_lays_down_every_file_with_nothing_left_to_fill_in(self):
        out, ok = render(BASE, BROKER, self.ON, {"edge.localCerts": "true", "edge.maxBody": "5MB"}, only="edge.yaml")
        self.assertTrue(ok, out)
        self.assertNotIn("{$", out)
        for path in self.FILES:
            self.assertIn("path: %s}" % path, out)
            with open(os.path.join(CHART, "edge", path)) as f:
                for line in f.read().splitlines():
                    if "{$" not in line:
                        self.assertIn(line, out)
        for line in ("https://brain.example.com {", "import certificates_local", "import to_broker_on", "max_size 5MB",
                     "import published_off", "import confirm_off", "import pages_off",
                     "reverse_proxy @to_broker brain-broker.default.svc.cluster.local:8100 {",
                     "reverse_proxy brain-api.default.svc.cluster.local:8080 {"):
            self.assertIn(line, out)

    def test_another_rule_or_name_leaves_the_pod_as_it_was(self):
        """Edge takes a change of its rules while it runs."""
        def pod(host):
            out, ok = render(BASE, BROKER, self.ON, {"edge.host": host}, only="edge.yaml")
            self.assertTrue(ok, out)
            return next(d for d in out.split("\n---\n") if "kind: Deployment" in d)
        self.assertEqual(pod("brain.example.com"), pod("other.example.com"))


class Pages(unittest.TestCase):
    WEB = {"webapp.enabled": "true", "webapp.origin": "https://www.example.com"}
    ON = {**Edge.ON, **WEB, "pages.enabled": "true", "pages.host": "pages.example.net", "pages.certificate.name": "pages-crt"}

    def test_off_by_default(self):
        out, ok = render(BASE, BROKER, Edge.ON, self.WEB)
        self.assertTrue(ok, out)
        self.assertNotIn("BRAIN_PAGES_HOST", out)
        self.assertNotIn("pages-certificate", out)

    def test_on_the_api_and_the_edge_are_told_of_the_same_host(self):
        out, ok = render(BASE, BROKER, self.ON)
        self.assertTrue(ok, out)
        for line in ('BRAIN_PAGES_HOST, value: "pages.example.net"', "import pages_on", "https://*.pages.example.net {",
                     "tls /certificates/pages.crt /certificates/pages.key", "{name: pages-certificate, mountPath: /certificates, readOnly: true}",
                     'secretName: "pages-crt"', 'items: [{key: "tls.crt", path: pages.crt}, {key: "tls.key", path: pages.key}]'):
            self.assertIn(line, out)

    def test_a_stand_with_its_own_issuer_needs_no_certificate(self):
        out, ok = render(BASE, BROKER, self.ON, {"edge.localCerts": "true", "pages.certificate.name": None})
        self.assertTrue(ok, out)
        self.assertNotIn("pages-certificate, mountPath", out)

    def test_what_cannot_run_stops_the_render(self):
        for change, says in (({"pages.host": None}, "pages.host"), ({"pages.host": "https://pages.example.net"}, "pages.host"),
                             ({"webapp.enabled": "false"}, "needs webapp"), ({"pages.certificate.name": None}, "pages.certificate.name")):
            out, ok = render(BASE, BROKER, self.ON, change)
            self.assertFalse(ok, change)
            self.assertIn(says, out)


class FirstInstall(unittest.TestCase):
    NEW = {"migrate.firstAdmin": None, "migrate.firstOperatorEmail": "ann@example.com"}

    def test_it_needs_an_address_and_no_id(self):
        out, ok = render(BASE, self.NEW)
        self.assertTrue(ok, out)
        self.assertIn('FIRST_OPERATOR_EMAIL, value: "ann@example.com"', out)
        self.assertNotIn("BRAIN_OPERATOR", out)

    def test_neither_an_address_nor_an_id_stops_the_render(self):
        nobody = {"migrate.firstAdmin": None}
        out, ok = render(BASE, nobody)
        self.assertFalse(ok)
        self.assertIn("migrate.firstOperatorEmail", out)
        for enough in ({"api.operator": OPERATOR}, {"migrate.firstAdmin": OPERATOR}, {"migrate.bootstrapFixture": "true"}):
            out, ok = render(BASE, nobody, enough)
            self.assertTrue(ok, out)
        out, ok = render(BASE, nobody, upgrade=True)          # an upgrade has its operator in the database
        self.assertTrue(ok, out)

    def test_the_operator_is_named_once_it_exists(self):
        for name in ("api.operator", "migrate.firstAdmin"):
            out, ok = render(BASE, self.NEW, {name: OPERATOR}, upgrade=True)
            self.assertTrue(ok, out)
            self.assertEqual(out.count('BRAIN_OPERATOR, value: "%s"' % OPERATOR), 1, name)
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


class CursorKey(unittest.TestCase):
    def test_more_than_one_api_pod_needs_the_one_cursor_key(self):
        out, ok = render(BASE, {"secrets.cursorKey.name": None})
        self.assertFalse(ok, out)
        self.assertIn("secrets.cursorKey", out)
        out, ok = render(BASE, {"secrets.cursorKey.name": None, "api.replicas": "1"})
        self.assertTrue(ok, out)
        self.assertNotIn("BRAIN_CURSOR_KEY", out)
        out, ok = render(BASE)
        self.assertTrue(ok, out)
        self.assertIn("secretKeyRef: {name: cursor, key: cursor.key}", out)


class Migrate(unittest.TestCase):
    def test_the_worker_runs_inside_the_api_and_has_no_pod_of_its_own(self):
        out, ok = render(BASE, {"worker.enabled": "true"})
        self.assertTrue(ok, out)
        self.assertNotIn("brain-worker", out)
        self.assertNotIn("args: [worker]", out)

    def test_the_connection_limits_reach_migrate_only_when_set(self):
        out, ok = render(BASE, only="migrate.yaml")
        self.assertTrue(ok, out)
        self.assertNotIn("CONN_LIMIT", out)
        out, ok = render(BASE, {"migrate.appConnLimit": "12", "migrate.dbConnLimit": "15"}, only="migrate.yaml")
        self.assertTrue(ok, out)
        self.assertIn('{name: APP_CONN_LIMIT, value: "12"}', out)
        self.assertIn('{name: DB_CONN_LIMIT, value: "15"}', out)

    def test_a_limit_that_is_no_whole_number_stops_the_render(self):
        for bad in ("0", "12a", "10000"):
            out, ok = render(BASE, {"migrate.dbConnLimit": bad}, only="migrate.yaml")
            self.assertFalse(ok, bad)
            self.assertIn("migrate.appConnLimit / migrate.dbConnLimit", out)


class ConnectionPins(unittest.TestCase):
    def test_the_image_s_own_list_by_default(self):
        out, ok = render(BASE, BROKER, only="broker.yaml")
        self.assertTrue(ok, out)
        self.assertNotIn("connection-pins", out)
        self.assertNotIn("CONNECTION_PINS", out)

    def test_a_deployment_s_own_list_is_mounted_and_named(self):
        doc = '{"contract": "connection_pins.v1", "connections": {"example": {"host": "api.example.com", "key_header": null}}}'
        out, ok = render(BASE, BROKER, {"broker.connectionPinsJson": doc}, only="broker.yaml")
        self.assertTrue(ok, out)
        self.assertIn("{name: VEXA_CONNECTIONS_PINS_FILE, value: /connection-pins/connection_pins.v1.json}", out)
        self.assertIn("{name: connection-pins, mountPath: /connection-pins, readOnly: true}", out)
        self.assertIn("{name: connection-pins, configMap: {name: brain-broker-connection-pins}}", out)
        held = json.loads(re.search(r'connection_pins\.v1\.json: ("(?:[^"\\]|\\.)*")', out).group(1))
        self.assertEqual(json.loads(held), json.loads(doc))
        self.assertIn("vexa.ai/connection-pins", out)

    def test_another_document_stops_the_render(self):
        for doc in ("nonsense", '{"contract": "oauth_clients.v1"}', '{"contract": "connection_pins.v1"}'):
            out, ok = render(BASE, BROKER, {"broker.connectionPinsJson": doc}, only="broker.yaml")
            self.assertFalse(ok, doc)
            self.assertIn("broker.connectionPinsJson", out)


class SigninProviders(unittest.TestCase):
    ACME = {"id": "acme", "name": "Acme", "issuer": "https://id.example.com", "authUrl": "https://id.example.com/a", "tokenUrl": "https://id.example.com/t",
            "clientId": "brain", "clientSecret.name": "acme-signin", "domains[0]": "example.com"}

    def listed(self, **change):
        return {"googleSignin.providers[0].%s" % k: v for k, v in dict(self.ACME, **change).items()}

    def test_none_by_default(self):
        out, ok = render(BASE, BROKER, only="api.yaml")
        self.assertTrue(ok, out)
        self.assertNotIn("SIGNIN_PROVIDERS", out)
        self.assertNotIn("/keys/signin", out)

    def test_a_provider_is_passed_as_settings_and_its_client_file_is_mounted(self):
        without, _ = render(BASE, BROKER, only="api.yaml")
        out, ok = render(BASE, BROKER, self.listed(), only="api.yaml")
        self.assertTrue(ok, out)
        added = [line for line in out.splitlines() if line not in without.splitlines()]
        self.assertEqual(len(added), 3, added)
        value = json.loads(json.loads(re.search(r'BRAIN_SIGNIN_PROVIDERS, value: ("(?:[^"\\]|\\.)*")', out).group(1)))
        self.assertEqual(value, [{"id": "acme", "name": "Acme", "issuer": "https://id.example.com", "auth_url": "https://id.example.com/a",
                                  "token_url": "https://id.example.com/t", "client_id": "brain", "secret_file": "/keys/signin/acme/client_secret",
                                  "domains": ["example.com"]}])
        self.assertIn("{name: signin-acme, mountPath: /keys/signin/acme, readOnly: true}", out)
        self.assertIn("{name: signin-acme, secret: {secretName: acme-signin}}", out)

    def test_a_provider_names_the_object_that_holds_its_client(self):
        out, ok = render(BASE, BROKER, self.listed(**{"clientSecret.name": None}))
        self.assertFalse(ok)
        self.assertIn("googleSignin.providers acme", out)


class OpenSignin(unittest.TestCase):
    EMPTY = {"googleSignin.allow": None, "googleSignin.hd": None}

    def test_empty_lists_need_open_signin(self):
        for mode in (None, "0"):
            out, ok = render(BASE, BROKER, self.EMPTY, {"googleSignin.open": mode})
            self.assertFalse(ok, mode)
            self.assertIn("googleSignin.allow", out)
        for mode in ("1", "invited"):
            out, ok = render(BASE, BROKER, self.EMPTY, {"googleSignin.open": mode}, only="api.yaml")
            self.assertTrue(ok, out)
            self.assertNotIn("BRAIN_GOOGLE_ALLOW", out)
            self.assertIn('BRAIN_OPEN_SIGNIN, value: "%s"' % mode, out)

    def test_lists_that_are_set_are_passed_in_every_mode(self):
        for mode in (None, "0", "1", "invited"):
            out, ok = render(BASE, BROKER, {"googleSignin.open": mode}, only="api.yaml")
            self.assertTrue(ok, out)
            self.assertIn('BRAIN_GOOGLE_ALLOW, value: "ann@example.com"', out)
            self.assertIn('BRAIN_GOOGLE_HD, value: "example.com"', out)


class StepUp(unittest.TestCase):
    ANN, BEN = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"

    def test_nobody_is_named_by_default(self):
        out, ok = render(BASE, BROKER, only="api.yaml")
        self.assertTrue(ok, out)
        self.assertNotIn("BRAIN_GOOGLE_STEPUP", out)

    def test_the_named_persons_are_the_only_line_added(self):
        without, _ = render(BASE, BROKER, only="api.yaml")
        out, ok = render(BASE, BROKER, {"googleSignin.stepUp[0]": self.ANN, "googleSignin.stepUp[1]": self.BEN}, only="api.yaml")
        self.assertTrue(ok, out)
        added = [line for line in out.splitlines() if line not in without.splitlines()]
        self.assertEqual(len(added), 1, added)
        self.assertIn('BRAIN_GOOGLE_STEPUP, value: "%s,%s"' % (self.ANN, self.BEN), added[0])

    def test_anything_but_a_person_id_stops_the_render(self):
        for named in ("ann@example.com", "*", self.ANN + "x"):
            out, ok = render(BASE, BROKER, {"googleSignin.stepUp[0]": named}, only="api.yaml")
            self.assertFalse(ok, named)
            self.assertIn("googleSignin.stepUp", out)


class SessionLife(unittest.TestCase):
    def test_the_seconds_are_written_in_digits(self):       # the core reads digits alone; a file's number reaches the chart as a float
        with tempfile.NamedTemporaryFile("w", suffix=".yaml") as f:
            f.write("googleSignin: {sessionSeconds: 2592000}\n")
            f.flush()
            for layers in ((BASE, BROKER), (BASE, BROKER, {"googleSignin.sessionSeconds": None})):
                out, ok = render(*layers, only="api.yaml", files=(f.name,))
                self.assertTrue(ok, out)
                self.assertIn('BRAIN_SESSION_SECONDS, value: "2592000"', out)


class Placement(unittest.TestCase):
    def test_any_node_by_default(self):
        out, ok = render(BASE, BROKER)
        self.assertTrue(ok, out)
        self.assertNotIn("nodeAffinity", out)

    def test_named_nodes_hold_the_pods_that_reach_the_database_alone(self):
        for template, held in (("api.yaml", 1), ("migrate.yaml", 1), ("broker.yaml", 0)):
            out, ok = render(BASE, BROKER, {"placement.nodes[0]": "one", "placement.nodes[1]": "two"}, only=template)
            self.assertTrue(ok, out)
            self.assertEqual(out.count('values: ["one","two"]'), held, template)


if __name__ == "__main__":
    unittest.main()
