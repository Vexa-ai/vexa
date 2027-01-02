"""What must never be in a Package, since everybody who gets it may read it: the address of a person, a key, a token."""
import re

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
FOR_EXAMPLES = re.compile(r"(?:^|\.)(?:example|test|invalid|localhost)$|^(?:[a-z0-9-]+\.)*example\.(?:com|org|net)$")
SECRET = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk_live_|sk_test_|rk_live_|rk_test_|sk-ant-|ghp_|gho_|github_pat_|xox[abp]-|AKIA|AIza)[A-Za-z0-9_-]{12,}"
                    r"|\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}|\bBearer [A-Za-z0-9._~+/-]{20,}")


def found(texts):
    """["library/models/book.py: an address at mail.example.org"], for {path: text}. What was found is never repeated, only where and what sort.
    An address counts unless its domain is kept for examples. A real name cannot be told from an invented one: that is the author's care"""
    out = []
    for path, text in sorted(texts.items()):
        out += ["%s: an address at %s" % (path, domain.lower()) for domain in EMAIL.findall(text) if not FOR_EXAMPLES.search(domain.lower())]
        if SECRET.search(text): out.append("%s: a key or a token" % path)
    return list(dict.fromkeys(out))
