"""What a release may not hold, since everyone signed in may read it: an email address that may be a real person's, a key, a token."""
import re

from pkg.read import Refused

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
RESERVED = re.compile(r"(?:^|\.)(?:example|test|invalid|localhost)$|^(?:[a-z0-9-]+\.)*example\.(?:com|org|net)$")
SECRET = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk_live_|sk_test_|rk_live_|rk_test_|sk-ant-|ghp_|gho_|github_pat_|xox[abp]-|AKIA|AIza)[A-Za-z0-9_-]{12,}"
                    r"|\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}|\bBearer [A-Za-z0-9._~+/-]{20,}")


def leaks(files):
    """["path: an email on <domain>", "path: a key or a token", ...]: each address on a domain that is not reserved for examples,
    our own included, and each text shaped like a key"""
    found = ["%s: an email on %s" % (path, domain.lower()) for path in sorted(files) for domain in EMAIL.findall(files[path])
             if not RESERVED.search(domain.lower())]
    found += ["%s: a key or a token" % path for path in sorted(files) if SECRET.search(files[path])]
    return list(dict.fromkeys(found))


def check_leaks(manifest, files):
    """Refuses a release whose files hold such an address. A real name cannot be told from a made-up one: that stays the author's care."""
    found = leaks(files)
    if found:
        raise Refused("%s %s: its release would publish %s; use a reserved domain (name@x.example, .test, .invalid) or an invented "
                      "name instead: a release is readable by everyone signed in" % (manifest["package"], manifest["version"], "; ".join(found[:5])))
