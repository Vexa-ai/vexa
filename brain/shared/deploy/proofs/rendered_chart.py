"""Does the chart render what it should, and refuse what cannot run? Read with `helm template`: no cluster, no image.

    python3 shared/deploy/proofs/rendered_chart.py        needs helm on the PATH
"""
import json
import os
import re
import subprocess
import unittest

CHART = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "helm", "charts", "brain")
DIGEST = "sha256:" + "0" * 64
EDGE = {"edge.host": "brain.example.com", "edge.image.repository": "edge", "edge.image.digest": DIGEST}
BASE = {"fullname": "brain", "image.digest": DIGEST, "database.firstKeeperEmail": "keeper@example.test", "networkPolicy.dbCidr": "10.0.0.1/32", **EDGE}
BROKER = {"broker.enabled": "true", "broker.image.repository": "broker", "broker.image.digest": DIGEST, "broker.keysSecretName": "keys",
          "broker.storeSecretName": "store"}
GATEWAY = {
    "broker.internalGateway.url": "http://gateway.vexa.svc.cluster.local:8056", "broker.internalGateway.namespace": "vexa",
    "broker.internalGateway.podLabels.app": "gateway", "broker.internalGateway.podPort": "8056"}


def render(*layers, upgrade=False, only=None):
    """(what helm printed, whether it rendered)"""
    values = {k: v for layer in layers for k, v in layer.items()}     # a later layer wins; None leaves the value unset
    sets = [x for k, v in values.items() if v is not None for x in
            (("--set-json", "%s=%s" % (k, json.dumps(v))) if v.startswith("{") else ("--set", "%s=%s" % (k, v.replace(",", "\\,"))))]
    done = subprocess.run(["helm", "template", "brain", CHART, *sets, *(["--is-upgrade"] if upgrade else []),
                           *(["--show-only", "templates/" + only] if only else [])], capture_output=True, text=True, timeout=60)
    return done.stdout + done.stderr, done.returncode == 0


class Database(unittest.TestCase):
    NOBODY = {"database.firstKeeperEmail": None}

    def test_only_the_jobs_get_the_way_of_the_owner_and_the_machine_s_key(self):
        """Whoever gets into the API must not find the way past every wall there."""
        everything = {**BROKER, "packages.folders[0]": "/packages/one", "packages.image": "brain-with-packages"}
        for template, allowed in (("api.yaml", False), ("verify.yaml", False), ("broker.yaml", False), ("edge.yaml", False),
                                  ("database.yaml", True), ("packages.yaml", True)):
            out, ok = render(BASE, everything, only=template)
            self.assertTrue(ok, out)
            self.assertEqual("brain-admin" in out, allowed, template)

    def test_the_first_packages_wait_for_a_person(self):
        """Before the first Keeper signed in they are refused, so an install that began them by itself would fail."""
        out, ok = render(BASE, {"packages.folders[0]": "/packages/one", "packages.image": "brain-with-packages"}, only="packages.yaml")
        self.assertTrue(ok, out)
        self.assertIn("suspend: true", out)
        self.assertNotIn("helm.sh/hook", out)

    def test_every_pod_may_stand_where_all_are_told_to(self):
        """One that may not waits for ever, and all that comes after it with it."""
        out, ok = render(BASE, {**BROKER, "packages.folders[0]": "/packages/one", "packages.image": "brain-with-packages",
                                "placement.tolerations[0].key": "kept", "placement.nodeSelector.pool": "main"})
        self.assertTrue(ok, out)
        pods = out.count(" containers:")
        self.assertGreater(pods, 5)
        self.assertEqual((out.count('tolerations: [{"key":"kept"}]'), out.count('nodeSelector: {"pool":"main"}')), (pods, pods))

    def test_not_all_copies_of_the_api_are_moved_at_once(self):
        """A machine is emptied for its upkeep, and both stand on it: for half a minute nobody would be answered."""
        out, ok = render(BASE, only="api.yaml")
        self.assertTrue(ok, out)
        [budget] = [part for part in out.split("\n---\n") if "kind: PodDisruptionBudget" in part]
        self.assertIn("maxUnavailable: 1", budget)
        self.assertIn("app.kubernetes.io/component: api}", budget)

    def test_a_new_brain_without_a_first_keeper_stops_the_render(self):
        out, ok = render(BASE, self.NOBODY)
        self.assertFalse(ok)
        self.assertIn("database.firstKeeperEmail", out)
        out, ok = render(BASE, self.NOBODY, upgrade=True)          # an upgrade has its Keeper in the database
        self.assertTrue(ok, out)

    def test_it_comes_before_the_api_and_is_tried_once(self):
        out, ok = render(BASE, only="database.yaml")
        self.assertTrue(ok, out)
        self.assertIn("helm.sh/hook: pre-install,pre-upgrade", out)
        self.assertIn("backoffLimit: 0", out)

    def test_without_the_hook_only_the_first_install_is_part_of_the_release(self):
        off = {"database.hook": "false"}
        first, ok = render(BASE, off, only="database.yaml")
        self.assertTrue(ok, first)
        self.assertNotIn("helm.sh/hook", first)
        self.assertIn("name: brain-database-install", first)
        self.assertIn("backoffLimit: 6", first)
        later, ok = render(BASE, off, upgrade=True, only="database.yaml")
        self.assertTrue(ok, later)
        self.assertIn("helm.sh/hook: pre-install,pre-upgrade", later)
        self.assertIn("name: brain-database\n", later)

    def test_the_api_may_open_as_many_connections_as_its_copies_need(self):
        """One copy more than run: a release starts a new one before an old one goes."""
        out, ok = render(BASE, {"api.replicas": "3", "api.poolMax": "10"}, only="database.yaml")
        self.assertTrue(ok, out)
        self.assertIn('{name: CORE_APP_CONNECTIONS, value: "48"}', out)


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
    FILES = ("every-host", "hosts/brain", "hosts/confirm", "hosts/published", "hosts/pages")

    def test_it_lays_down_every_file_with_nothing_left_to_fill_in(self):
        out, ok = render(BASE, BROKER, {"edge.localCerts": "true"}, only="edge.yaml")
        self.assertTrue(ok, out)
        self.assertNotIn("{$", out)
        for path in self.FILES:
            self.assertIn("path: %s}" % path, out)
            with open(os.path.join(CHART, "edge", path)) as f:
                for line in f.read().splitlines():
                    if "{$" not in line:
                        self.assertIn(line, out)
        for part in ("https://brain.example.com", "brain-broker.default.svc.cluster.local:8100", "brain-api.default.svc.cluster.local:8080"):
            self.assertIn(part, out)


class ThePages(unittest.TestCase):
    ON = {"pages.enabled": "true", "pages.host": "pages.example.net", "pages.certificate.name": "pages-crt"}

    def test_on_the_api_and_edge_are_told_of_the_same_host(self):
        out, ok = render(BASE, self.ON)
        self.assertTrue(ok, out)
        for line in ('BRAIN_PAGES_HOST, value: "pages.example.net"', "https://*.pages.example.net",
                     "{name: pages-certificate, mountPath: /certificates, readOnly: true}",
                     'secretName: "pages-crt"', 'items: [{key: "tls.crt", path: pages.crt}, {key: "tls.key", path: pages.key}]'):
            self.assertIn(line, out)

    def test_what_cannot_run_stops_the_render(self):
        for change, says in (({"pages.host": None}, "pages.host"), ({"pages.host": "https://pages.example.net"}, "pages.host"),
                             ({"pages.certificate.name": None}, "pages.certificate.name")):
            out, ok = render(BASE, self.ON, change)
            self.assertFalse(ok, change)
            self.assertIn(says, out)


class Confirm(unittest.TestCase):
    ON = {"confirm.enabled": "true", "confirm.host": "yes.example.com"}

    def test_the_place_of_a_yes_has_a_host_of_its_own(self):
        out, ok = render(BASE, self.ON, only="api.yaml")
        self.assertTrue(ok, out)
        self.assertIn('{name: CONFIRM_ORIGIN, value: "https://yes.example.com"}', out)
        for change, says in (({"confirm.host": "brain.example.com"}, "confirm.host"), ({"confirm.host": None}, "confirm.host")):
            out, ok = render(BASE, self.ON, change)
            self.assertFalse(ok, change)
            self.assertIn(says, out)


class ConnectionPins(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
