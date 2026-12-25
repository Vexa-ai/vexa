"""A signed call to the broker (connections/broker.signed), offline, with a cryptography build that has no ML-DSA-65: with no
post-quantum key set it is signed with the Ed25519 key alone; with one set it is refused as having no signing key, never a crash.
One line for each check; exit 1 on any failure."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from core.api.connections import broker
from core.tests import client
import importlib.abc, tempfile

C = client.Checks()
d = tempfile.mkdtemp()
key = os.path.join(d, "broker.key")
with open(key, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
os.environ.update(BRAIN_BROKER_URL="http://broker.invalid", BRAIN_BROKER_SIGNING_KEY=key)
os.environ.pop("BRAIN_BROKER_SIGNING_KEY_PQ", None)


class NoMLDSA(importlib.abc.MetaPathFinder):
    """a cryptography build without ML-DSA-65"""
    def find_spec(s, name, path, target=None):
        if name == "cryptography.hazmat.primitives.asymmetric.mldsa": raise ImportError("no ML-DSA-65 in this build")


sys.modules.pop("cryptography.hazmat.primitives.asymmetric.mldsa", None)
sys.meta_path.insert(0, NoMLDSA())

try: r, err = broker.signed("/request", {"v": 1}), None
except Exception as e: r, err = None, e
C.add("no post-quantum key: the call is signed with the Ed25519 key alone", r is not None and r.get_header("Brain-signature", "").startswith("ed25519=")
      and r.get_header("Brain-signature-pq") is None, repr(err))

pq = os.path.join(d, "broker.pq.key")
with open(pq, "wb") as f: f.write(open(key, "rb").read())
os.environ["BRAIN_BROKER_SIGNING_KEY_PQ"] = pq
try: broker.signed("/request", {"v": 1}); err = None
except Exception as e: err = e
C.add("a post-quantum key set on a build without ML-DSA-65: refused as no signing key", isinstance(err, broker.NoBroker), repr(err))

from cryptography.exceptions import UnsupportedAlgorithm
load = serialization.load_pem_private_key
with open(pq, "wb") as f:                                             # a key file of its own, which stands for the ML-DSA-65 one
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
def no_mldsa_load(data, password, *a, **k):                           # such a build does not know an ML-DSA-65 key file
    if b"PRIVATE KEY" in data and data == open(pq, "rb").read(): raise UnsupportedAlgorithm("unknown key type")
    return load(data, password, *a, **k)
serialization.load_pem_private_key = no_mldsa_load
try: broker.signed("/request", {"v": 1}); err = None
except Exception as e: err = e
serialization.load_pem_private_key = load
C.add("an ML-DSA-65 key file that the build cannot load: refused as no signing key", isinstance(err, broker.NoBroker), repr(err))

C.done("test_broker_signed")
