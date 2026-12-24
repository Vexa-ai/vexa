"""STAND ONLY: throwaway keys, Grants and the broker's env for the witness. Nothing real."""
import datetime, json, os, secrets, sys, uuid
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

D = sys.argv[1]
os.makedirs(os.path.join(D, "keys"), exist_ok=True)
for role in ("agent", "human", "sensors", "git", "bots", "signals"):   # the last three: keys the broker no longer reads
    open(os.path.join(D, "keys", role + ".key"), "w").write(secrets.token_hex(32) + "\n")
open(os.path.join(D, "keys", "store.key"), "w").write(secrets.token_hex(32) + "\n")
pem_pub = lambda k: k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
gw = Ed25519PrivateKey.generate()
open(os.path.join(D, "keys", "gateway.pub"), "wb").write(pem_pub(gw))
# STAND ONLY: the gateway's private half, so the witness can sign an agent-role identity (the checks of deleted routes)
open(os.path.join(D, "gateway.key"), "wb").write(gw.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                                serialization.NoEncryption()))
core = Ed25519PrivateKey.generate()
open(os.path.join(D, "core.key"), "wb").write(core.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                                serialization.NoEncryption()))
open(os.path.join(D, "core.pub"), "wb").write(pem_pub(core))
open(os.path.join(D, "core.token"), "w").write("stand-core-token\n")
person, broker_id = str(uuid.uuid4()), str(uuid.uuid4())
at = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=5)
reads = ["gmail.history.list", "gmail.messages.list", "gmail.messages.get"]
spec = {"info_reader": ("gmail-info", reads), "info_drafter": ("gmail-info", ["gmail.drafts.create"]),
        "owner_reader": ("gmail-operator", reads), "owner_drafter": ("gmail-operator", ["gmail.drafts.create"]),
        "info_superset": ("gmail-info", reads),
        "info_wrong_account": ("gmail-info", reads)}
grants, names = {}, {"person": person}
for name, (conn, calls) in spec.items():
    gid = str(uuid.uuid4())
    names[name] = gid
    grants[gid] = {"id": gid, "by": person, "at": at.isoformat(),
                   "body": {"kind": "Grant", "connection": conn, "person": person, "automation": str(uuid.uuid4()),
                            "expires": (at + datetime.timedelta(days=90)).isoformat(), "calls": calls}}
json.dump(grants, open(os.path.join(D, "grants.json"), "w"))
json.dump(names, open(os.path.join(D, "names.json"), "w"))
k = os.path.join(D, "keys")
env = {"VEXA_CONNECTIONS_STATE_DIR": os.path.join(D, "state"), "VEXA_CONNECTIONS_STORE": "local",
       "VEXA_CONNECTIONS_STORE_KEY_FILE": k + "/store.key",
       **{"VEXA_CONNECTIONS_%s_KEY_FILE" % r.upper(): "%s/%s.key" % (k, r) for r in ("agent", "human", "sensors")},
       "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE": k + "/gateway.pub",
       "VEXA_CONNECTIONS_GOOGLE_CLIENT_ID": "stand-client.apps.googleusercontent.com",
       "VEXA_CONNECTIONS_GOOGLE_CLIENT_SECRET": "stand-client-secret",
       "VEXA_CONNECTIONS_PRODUCT_REDIRECT": "https://brain.example.test/api/auth/callback/google",
       "VEXA_CONNECTIONS_ROUTES": "brain",
       "VEXA_BROKER_CORE_PUBLIC_KEY_FILE": os.path.join(D, "core.pub"),
       "VEXA_BROKER_GMAIL_MAILBOXES": json.dumps([
           {"connection": "gmail-info", "mailbox": "info@example.test", "collection": "support"},
           {"connection": "gmail-operator", "mailbox": "owner@example.test", "collection": "owner-mail"}]),
       "VEXA_BROKER_IDENTITY": broker_id, "VEXA_BROKER_CORE_URL": "http://127.0.0.1:8000",
       "VEXA_BROKER_CORE_TOKEN_FILE": os.path.join(D, "core.token"),
       "SSL_CERT_FILE": os.path.join(D, "ca.pem"), "STAND_BROKER_ID": broker_id}
open(os.path.join(D, "broker.env"), "w").write("".join("export %s='%s'\n" % (a, b) for a, b in env.items()))
