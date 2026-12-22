"""pkg.people_match · who in a call is which Person: exact matches only, never a guess.

A call's people come as text: a calendar's "Ana Silva <ana@example.com>", a platform's "Silva, Ana", a transcript's speaker
"ana silva". match() links one to a Person by, in order:

  1. its email, when it carries one, against the Person's email (case-insensitive);
  2. its name against the Person's name and recorded aliases, the same words in any order ("Silva, Ana" = "Ana Silva"),
     case, spaces and the comma set aside. A word left out or spelt otherwise is no match: nothing here is fuzzy.

Several Persons equally matched is "ambiguous", none is "unmatched": neither is linked. Pure: no reads, no writes."""
import re
import unicodedata

EMAIL_IN = re.compile(r"^\s*(?P<name>.*?)\s*<\s*(?P<email>[^<>\s@]+@[^<>\s@]+)\s*>\s*$")
BARE_EMAIL = re.compile(r"^\s*[^<>\s@]+@[^<>\s@]+\.[^<>\s@]+\s*$")


def parse(text):
    """one participant's text -> (name, email or None)"""
    t = (text or "").strip()
    m = EMAIL_IN.match(t)
    if m: return m.group("name").strip().strip('"').strip(), m.group("email").lower()
    if BARE_EMAIL.match(t): return "", t.strip().lower()
    return t, None


NOTE = re.compile(r"\s*[(\[][^()\[\]]*[)\]]")   # "Ana Silva (She, Her)", "Ana Silva [Guest]": a platform's note beside the name


def words(name):
    """a name's words, case and width folded; a bracketed note ("(He, Him)"), the comma of "Last, First" and extra spaces set aside"""
    n = NOTE.sub(" ", unicodedata.normalize("NFKC", name or "")).casefold().replace(",", " ")
    return [w for w in n.split() if w]


def clean(name):
    """the name as a person reads it: a bracketed note ("(She, Her)") and extra spaces set aside, its own case kept"""
    return " ".join(NOTE.sub(" ", unicodedata.normalize("NFKC", name or "")).split())


def name_key(name):
    """the same for "Ana Silva", "Silva, Ana" and "ana  silva"; None for a name of fewer than two words, which names nobody exactly"""
    w = words(name)
    return tuple(sorted(w)) if len(w) >= 2 else None


PLACEHOLDER = re.compile(r"^(speaker|participant|guest|user|unknown|attendee|caller|presenter)(\s*[#-]?\s*\d+)?$|^(unknown|unidentified)\s+(speaker|participant|user)$|^\d+$")


def placeholder(name):
    """"Speaker 1", "Unknown", "Guest 2": a platform's stand-in, nobody's name; never matched, never offered as a Person"""
    return bool(PLACEHOLDER.match(" ".join(words(name))))


def last_first(name):
    """"Silva, Ana": the platform's order (Teams), told apart in the counts"""
    return bool(re.match(r"^\s*[^,]+,\s*[^,]+\s*$", name or ""))


class Index:
    """the Persons one may link to, by email and by name key. persons: [{id, name, email, other_emails, aliases}]"""

    def __init__(self, persons):
        self.by_email, self.by_name, self.names = {}, {}, {}
        for p in persons:
            pid = p.get("id")
            if not pid: continue
            self.names[pid] = p.get("name") or ""
            em = p.get("email")
            ot = p.get("other_emails")      # a Person's further addresses (People 1.49.12): each matches the same record
            for e in (em if isinstance(em, list) else [em]) + (ot if isinstance(ot, list) else []):
                if isinstance(e, str) and "@" in e: self.by_email.setdefault(e.strip().lower(), set()).add(pid)
            al = p.get("aliases")
            for n in [p.get("name")] + (al if isinstance(al, list) else []):
                k = name_key(n) if isinstance(n, str) else None
                if k: self.by_name.setdefault(k, set()).add(pid)

    def match(self, text):
        """-> {"state": linked | ambiguous | unmatched, "person": id or None, "how": email | name | None, "among": [ids], "name", "email"}"""
        name, email = parse(text)
        out = {"name": name, "email": email, "person": None, "how": None, "among": []}
        if email and email in self.by_email:
            ids = sorted(self.by_email[email])
            if len(ids) == 1: return dict(out, state="linked", person=ids[0], how="email")
            return dict(out, state="ambiguous", among=ids, how="email")
        k = name_key(name)
        ids = sorted(self.by_name.get(k, ())) if k else []
        if len(ids) == 1: return dict(out, state="linked", person=ids[0], how="name")
        if ids: return dict(out, state="ambiguous", among=ids, how="name")
        return dict(out, state="unmatched")


def participants(attendees, speakers):
    """a call's people, each once: its calendar's attendees (with their emails) first, then the speakers no attendee already names;
    a platform's stand-ins ("Speaker 1", "Unknown") left out"""
    out, seen_names, seen_emails = [], set(), set()
    for t in list(attendees or []) + list(speakers or []):
        if not isinstance(t, str) or not t.strip(): continue
        name, email = parse(t)
        if not email and (not words(name) or placeholder(name)): continue   # only a note ("(He, Him)"), or a stand-in
        k = name_key(name) or tuple(words(name))
        if (email and email in seen_emails) or (k and k in seen_names): continue
        if email: seen_emails.add(email)
        if k: seen_names.add(k)
        out.append(t.strip())
    return out
