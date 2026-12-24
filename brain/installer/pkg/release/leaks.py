"""What a release's files would publish that may be a real person's. Everyone signed in may read a release."""
import re

from pkg.read import Refused

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
RESERVED = re.compile(r"(?:^|\.)(?:example|test|invalid|localhost)$|^(?:[a-z0-9-]+\.)*example\.(?:com|org|net)$|^(?:[a-z0-9-]+\.)*vexa\.ai$")


def leaks(files):
    """["path: an email on <domain>", ...] for each address on a domain that is not reserved for examples, nor this project's own"""
    found = ["%s: an email on %s" % (path, domain.lower()) for path in sorted(files) for domain in EMAIL.findall(files[path])
             if not RESERVED.search(domain.lower())]
    return list(dict.fromkeys(found))


def check_leaks(manifest, files):
    """Refuses a release whose files hold such an address. A real name cannot be told from a made-up one: that stays the author's care."""
    found = leaks(files)
    if found:
        raise Refused("%s %s: its release would publish %s; use a reserved domain (name@x.example, .test, .invalid) or an invented "
                      "name instead: a release is readable by everyone signed in" % (manifest["package"], manifest["version"], "; ".join(found[:5])))
