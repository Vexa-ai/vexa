"""entities.py — the ONE write that turns something learned into a page in the knowledge graph.

PRD decision 24 (founder, 2026-09-02): *"how to update the agent so that it updates entities
whenever there is a chance for that? so it does not hesitate creating pages"*. Hesitation was never
a prompt problem — it was a **cost** problem. Recording one fact about a person meant: guess whether
a page exists, read it, invent a shape, merge without clobbering, remember the wikilink rule, and
commit. Six decisions for one sentence, so the agent skipped it and wrote prose instead. This module
collapses all six into one call that is safe to make on a maybe.

Deliberately a PURE FUNCTION OVER A DIRECTORY: no HTTP, no docker, no git required, so it is
offline-provable and the same code serves the control-plane endpoint, the MCP tool that forwards to
it, and the tests. Committing is a separate, optional step (``commit_entity``) — the caller owns the
repo, and a caller mid-turn on a workspace another writer owns must be able to write without
committing at all.

⚠ FRONTMATTER VOCABULARY. The tool's ARGUMENTS are the founder's words — ``kind`` and ``name`` — but
the KEYS written to the page are the ones this workspace's readers already use: ``type``, ``id``,
``title`` (``behavior/workspaces/default/kg/templates/*.md``, the terminal's wikilink resolver, the
per-type ``index.md`` files). Writing ``kind:``/``name:`` instead would have produced pages that look
right and are invisible to every existing reader — the exact defect ``workspace_write``'s CONFIG_VOCAB
guard exists to refuse. ``aliases``/``created``/``sources`` are added on top; nothing is renamed.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import unicodedata
from pathlib import Path

from workspaces.shared.gitexec import run_git
from workspaces.shared import workspace_paths as _wp

# The five kinds decision 24 names. A kind outside this set is refused rather than guessed into a new
# directory: a directory nothing indexes is a page nobody will ever find again.
KINDS = ("person", "company", "meeting", "project", "decision")

ENTITIES_DIR = "kg/entities"
INDEX_PATH = "kg/INDEX.md"
MISSING_PATH = "kg/MISSING.md"

_FRONTMATTER = re.compile(r"^---\n([\s\S]*?)\n---\n?")
_WIKILINK = re.compile(r"\[\[([^\[\]|]+)(?:\|[^\[\]]*)?\]\]")
# `## 2026-09-02` was the whole page before decision 24.6; `### 2026-09-02` under `## Timeline`
# is where the same entry lives now. BOTH are read, because "when was this page last actually
# learned about" has to keep answering across a migration that happens one page at a time —
# and the desk README orders its cards on this answer.
_DATED_HEADING = re.compile(r"^#{2,3}\s+(\d{4}-\d{2}-\d{2})\s*$", re.M)
_BULLET = re.compile(r"^\s*[-*]\s+(.+?)\s*$", re.M)

# The index is mounted into EVERY dispatch, so it is a prompt-budget line item, not a report.
INDEX_MAX_ROWS = 400


class EntityRefused(ValueError):
    """A write this module will not perform, carrying the reason the CALLER has to act on.

    Refusals are the point of the interface, not its edge: "a page carries only what was said or
    read, with its source" (decision 24.5) is enforceable only if a sourceless fact cannot be
    written at all. A rule that is merely asked for is a rule the model obeys about half the time —
    the grounding gate measured exactly that."""


class EntityMalformed(EntityRefused):
    """An ARGUMENT this module could not read — a shape error, not a rule the caller broke.

    The two are different answers and the endpoint gives them different status codes. A sourceless
    fact is a well-formed request whose refusal IS the product (422: read the sentence, fix the
    fact, do not retry). A `connections` entry with no name is a request the writer could not parse
    at all (400: here is the shape, send the same facts again in it).

    ⚠ IT EXISTS BECAUSE THE ALTERNATIVE WAS A 500. `connections=[{"from": …, "type": …}]` — a
    plausible guess at the shape, made by a live agent mid-walk on 2026-09-06 — reached `c["name"]`
    inside the writing loop and raised `KeyError: 'name'`, which the endpoint could only render as
    "internal server error": no shape named, nothing for the agent to fix, and a reciprocal chip
    already written onto the neighbour's page by the same loop (Vexa-ai/vexa#1589).

    It SUBCLASSES `EntityRefused` so that every caller which already catches a refusal keeps
    working unchanged; the endpoint, which wants the finer answer, catches this one first."""


def entity_pages(root, kind: str):
    """``(filename, text, mtime)`` for each ``*.md`` page directly in ``kg/entities/<kind>``, reached
    without following a link. Yields nothing when ``kg``, ``entities`` or ``<kind>`` is a symlink
    (the whole directory is somebody else's then), and skips a page that is a link or not a regular
    file — so a planted link can never fold another tenant's page into this workspace's name index,
    ``INDEX.md``, the desk README or the dated-pages view. ``index.md`` (the generated listing) is
    skipped. Text is decoded with errors replaced, as every reader of a page here always did."""
    rel_dir = f"{ENTITIES_DIR}/{kind}"
    for name in _wp.list_files_inside(root, rel_dir, suffix=".md"):
        if name == "index.md":
            continue
        rel = f"{rel_dir}/{name}"
        data = _wp.read_bytes_inside(root, rel)
        if data is None:
            continue
        st = _wp.stat_inside(root, rel)
        yield name, data.decode("utf-8", errors="replace"), (st.st_mtime if st else 0.0)


def _kind_entries(root, kind: str):
    """``(filename, text)`` — :func:`entity_pages` without the mtime."""
    for name, text, _mtime in entity_pages(root, kind):
        yield name, text


# THE TRANSLITERATION TABLE (#1783). NFKD has nothing to fold a Cyrillic or Greek letter to, so a
# name written in either script slugified to "" and `entity_upsert` refused it outright. One small
# fixed table (lowercase letter:latin, space-separated; a two-letter key is a digraph and wins over
# its first letter), applied to each letter before the ascii
# fold: Cyrillic as ICAO Doc 9303 spells it for passports (plus the Ukrainian, Belarusian and South
# Slavic letters), Greek as ELOT 743 simplified. Latin letters are not in it, so every name that was
# writable before keeps exactly the slug it had. The terminal's `entitySlug`
# (clients/terminal/src/ui-kit/docLinks.tsx) carries this string verbatim and shared/checks/parity.json
# holds the two to one spelling: change one, change both.
_TRANSLIT = ("а:a б:b в:v г:g д:d е:e ж:zh з:z и:i й:i к:k л:l м:m н:n о:o п:p р:r с:s т:t у:u "
             "ф:f х:kh ц:ts ч:ch ш:sh щ:shch ъ:ie ы:y ь: э:e ю:iu я:ia ё:e є:ie і:i ї:i ґ:g ў:u "
             "ђ:dj ј:j љ:lj њ:nj ћ:c џ:dz ѓ:gj ќ:kj ѕ:dz α:a β:v γ:g δ:d ε:e ζ:z η:i θ:th ι:i κ:k "
             "λ:l μ:m ν:n ξ:x ο:o π:p ρ:r σ:s ς:s τ:t υ:y φ:f χ:ch ψ:ps ω:o ου:ou")
_TRANSLIT_MAP = dict(pair.split(":", 1) for pair in _TRANSLIT.split(" "))


def _transliterate(text: str) -> str:
    """Each letter the table knows becomes its Latin spelling; everything else passes through
    untouched for the ascii fold. A letter the table knows only by its base (an accented Greek
    vowel, a Cyrillic letter with a diacritic) is looked up by that base."""
    def base(ch: str) -> str:
        return unicodedata.normalize("NFKD", ch)[:1].lower()

    chars, out, i = list(unicodedata.normalize("NFC", text)), [], 0
    while i < len(chars):
        ch = chars[i]
        if ch.isascii():
            out.append(ch)
            i += 1
            continue
        pair = base(ch) + base(chars[i + 1]) if i + 1 < len(chars) else ""
        if pair in _TRANSLIT_MAP:
            out.append(_TRANSLIT_MAP[pair])
            i += 2
            continue
        t = _TRANSLIT_MAP.get(ch.lower())
        if t is None:
            t = _TRANSLIT_MAP.get(base(ch))
        out.append(ch if t is None else t)
        i += 1
    return "".join(out)


def _fnv1a32(text: str) -> str:
    """FNV-1a, 32 bits, over UTF-8 — chosen because the terminal can compute the same value
    synchronously, with no crypto API, and a slug must be computable on both sides."""
    h = 0x811C9DC5
    for b in text.encode("utf-8"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def slugify(name: str) -> str:
    """kebab-case ascii, the shape the templates promise (``id: <slug>`` matches the filename).

    ONE SLUGIFIER, and the whole point of it being one is that every caller lands on the SAME
    filename for the same name (F200). An apostrophe is DROPPED, never turned into a hyphen: "Keith
    O'Donnell" is "keith-odonnell", not "keith-o-donnell" — measured live, `entity_upsert` produced
    the hyphenated form for a page that already existed under the dropped one (a human/agent typing
    the filename by hand, via `workspace_write`, naturally wrote it without the hyphen), so the two
    calls disagreed on this person's slug and a second page was created for the first one's subject.
    Treating the apostrophe as an ordinary separator character is what did it: every OTHER
    non-alnum run still becomes one hyphen, so a name is never assembled by both rules at once.

    EVERY NAME WITH A LETTER OR DIGIT GETS A SLUG (#1783). Cyrillic and Greek are transliterated
    (``_TRANSLIT``); a name in a script with no table that would otherwise leave nothing — CJK,
    Arabic, Hebrew — becomes ``u-<fnv1a32 of the name>``, stable across calls and processes. A name
    the old rule could already slug is unchanged, so no existing page moves."""
    # Apostrophe (straight/curly) stripped BEFORE the ascii-encode: NFKD has no compatibility
    # decomposition for the curly form (U+2019) to an ascii base character, so `encode("ascii",
    # "ignore")` would already have silently dropped it by the time a `.replace()` after that step
    # could ever see it — leaving the straight apostrophe as the only one actually handled.
    raw = str(name or "").replace("'", "").replace("’", "")
    s = _ascii_slug(_transliterate(raw))
    if not s and any(ch.isalnum() for ch in raw):
        key = " ".join(unicodedata.normalize("NFC", raw).lower().split())
        return f"u-{_fnv1a32(key)}"
    return s


def _ascii_slug(text: str) -> str:
    """Accents folded, every other non-ascii character dropped, non-alnum runs one hyphen, ≤80."""
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s[:80]


def entity_rel_path(kind: str, name: str) -> str:
    kind = (kind or "").strip().lower()
    if kind not in KINDS:
        raise EntityRefused(f"{kind!r} is not an entity kind — one of {', '.join(KINDS)}")
    slug = slugify(name)
    if not slug:
        raise EntityRefused("an entity needs a name that survives slugification")
    return f"{ENTITIES_DIR}/{kind}/{slug}.md"


def _pre_transliteration_slug(name: str) -> str:
    """The slug a name had before #1783 taught ``slugify`` Cyrillic and Greek: only its Latin part."""
    return _ascii_slug(str(name or "").replace("'", "").replace("’", ""))


def _existing_rel_path(root, kind: str, name: str) -> str:
    """``entity_rel_path``, except that a MIXED-script name ("ООО Ромашка LLC") whose page was
    written before #1783 under its Latin part alone (``llc.md``) keeps landing on that page while
    no page exists at the new slug — so the transliteration does not split one subject into two.
    Only a page whose ``title`` is this very name counts; any other page at that path is another
    subject's."""
    rel = entity_rel_path(kind, name)
    old = _pre_transliteration_slug(name)
    if not old or rel.endswith(f"/{old}.md") or _wp.read_text_inside(root, rel) is not None:
        return rel
    legacy = f"{ENTITIES_DIR}/{kind.strip().lower()}/{old}.md"
    text = _wp.read_text_inside(root, legacy)
    if text is not None and _fm_get(split_frontmatter(text)[0], "title") == str(name).strip():
        return legacy
    return rel


def split_frontmatter(text: str) -> tuple[list[str], str]:
    """``(frontmatter lines, body)``. Lines are kept RAW — comments, ordering, keys this module has
    never heard of. A page a human edited must come back out the way they left it."""
    m = _FRONTMATTER.match(text or "")
    if not m:
        return [], text or ""
    return m.group(1).splitlines(), text[m.end():]


def _strip_comment(value: str) -> str:
    """Cut a trailing YAML comment: a ``#`` after whitespace, outside a quoted scalar. A quote only
    opens a scalar where one can start (the value's first character, or after ``[`` or ``,``), so
    an apostrophe inside a bare title is text. Cutting at ANY ``#`` truncated a quoted source such
    as ``"Slack #general"``, which ``_render_list`` writes quoted for exactly that reason."""
    quote, prev, last = "", " ", ""
    for i, ch in enumerate(value):
        if quote:
            if ch == quote and not (quote == '"' and prev == "\\"):
                quote = ""
        elif ch in "\"'" and last in ("", "[", ","):
            quote = ch
        elif ch == "#" and prev in " \t":
            return value[:i]
        prev = ch
        if not ch.isspace():
            last = ch
    return value


def _fm_get(lines: list[str], key: str) -> str | None:
    for ln in lines:
        k, sep, v = ln.partition(":")
        if sep and k.strip() == key:
            return _strip_comment(v).strip()
    return None


def _fm_set(lines: list[str], key: str, value: str) -> list[str]:
    out, done = [], False
    for ln in lines:
        k, sep, _ = ln.partition(":")
        if sep and k.strip() == key and not done:
            out.append(f"{key}: {value}")
            done = True
        else:
            out.append(ln)
    if not done:
        out.append(f"{key}: {value}")
    return out


def _list_field(raw: str | None) -> list[str]:
    """Read a one-line YAML flow list (``[a, "b, c"]``) back into its items.

    QUOTE-AWARE, because ``_render_list`` quotes any item that carries a comma. Splitting the raw
    text on every comma turned ONE source, ``"Zoom call 17, 2026-10-09 14:07 UTC"``, into two
    items, and each later upsert of the same source appended it again beside its own halves — the
    doubled `## Sources` a person found on their page. A double-quoted item is read with JSON
    escapes (the subset of YAML's that ``_render_list`` writes), a single-quoted one with YAML's
    doubled-quote escape, and a bare item as the trimmed text it always was."""
    raw = (raw or "").strip()
    if not raw or raw in ("[]", "~", "null"):
        return []
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    items, buf, quote, i = [], [], "", 0
    while i < len(raw):
        ch = raw[i]
        if quote == '"':
            buf.append(ch)
            if ch == "\\" and i + 1 < len(raw):
                buf.append(raw[i + 1])
                i += 1
            elif ch == '"':
                quote = ""
        elif quote == "'":
            buf.append(ch)
            if ch == "'":
                if raw[i + 1:i + 2] == "'":
                    buf.append("'")
                    i += 1
                else:
                    quote = ""
        elif ch in "\"'" and not "".join(buf).strip():
            buf, quote = [ch], ch
        elif ch == ",":
            items.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    items.append("".join(buf))
    return [v for v in (_unquote(p.strip()) for p in items) if v]


def _unquote(item: str) -> str:
    if len(item) >= 2 and item[0] == item[-1] == '"':
        try:
            return str(json.loads(item)).strip()
        except ValueError:
            return item[1:-1].strip()
    if len(item) >= 2 and item[0] == item[-1] == "'":
        return item[1:-1].replace("''", "'").strip()
    return item


#: A flow-list item that YAML (and ``_list_field``) would read differently written bare: it carries
#: a separator or a quote, opens with an indicator character, or contains `: ` / ` #`.
_NEEDS_QUOTES = re.compile(r"""[,\[\]{}"']|^[\s&*!|>%@`?-]|\s$|:\s|:$|\s#""")


def _render_item(item: str) -> str:
    return json.dumps(item, ensure_ascii=False) if _NEEDS_QUOTES.search(item) else item


def _render_list(items) -> str:
    """Write items as a one-line YAML flow list, quoting each that would not read back as itself.

    DEDUPLICATED BY VALUE, and an item written before this fix as the comma-split halves of a value
    now being added is folded back into it: a page that already carries ``Zoom call 17`` and
    ``2026-10-09 14:07 UTC`` side by side, re-upserted with the source they were cut from, ends up
    with that one source instead of three."""
    seen, out = set(), []
    for i in items:
        i = str(i).strip()
        if i and i not in seen:
            seen.add(i)
            out.append(i)
    for whole in [i for i in out if "," in i]:
        halves = [h.strip() for h in whole.split(",") if h.strip()]
        if len(halves) > 1 and all(h in seen for h in halves):
            out = [i for i in out if i not in halves]
    return "[" + ", ".join(_render_item(i) for i in out) + "]"


def _normalise(fact: str) -> str:
    """What "the same fact" means for idempotency: same words, ignoring case, punctuation and the
    wikilink brackets. Without dropping the brackets, a fact re-stated after its subject got a page
    would append a near-duplicate line, and the page grows by a paragraph per turn forever."""
    s = _WIKILINK.sub(r"\1", str(fact or ""))
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower())
    return " ".join(s.split())


# Every recorded fact ends `- <fact> - source: <where it came from>`, so the stored line and the
# fact the caller passes are never byte-identical. Comparing them raw made "idempotent on identical facts"
# quietly false: the same sentence, re-stated next turn, appended again with a second source. Strip
# the attribution before comparing — the fact is the claim, not the provenance of this telling.
_SOURCE_SUFFIX = re.compile(r"(?<!\s)\s+—\s+source:\s.*$")


def existing_facts(text: str) -> set[str]:
    out = set()
    for b in _BULLET.findall(text or ""):
        n = _normalise(_SOURCE_SUFFIX.sub("", b))
        if n:
            out.add(n)
    return out


def wikilinks(texts) -> list[str]:
    out, seen = [], set()
    for t in texts:
        for name in _WIKILINK.findall(str(t or "")):
            n = name.strip()
            if n and n.lower() not in seen:
                seen.add(n.lower())
                out.append(n)
    return out


# ── a wikilink can be a REFERENCE, not a name (Vexa-ai/vexa#1620) ────────────────────────────────
#
# ⚠ MEASURED 2026-09-06, fr_e96aa977edd14de8. A research job wrote the Example Bank org chart to
# `structure.md` and linked it from every person page it produced as `[[structure]]`. The write-back
# read the link as a person nobody had paged and asked for a page called "Structure": every wikilink
# was a person/company chip, and a link to a DOCUMENT is not that.
#
# Two tests, either of which makes a link a reference. It already names a page in a workspace this
# turn has mounted — a page the reader can open is not missing wherever it lives. Or it is SPELLED
# like a file: a path, a filename, or a bare lowercase/kebab stem, which is how a document is named
# and never how a person, a company or a meeting is written. The spelling test is shape-only, the
# same trade `links._form_of` makes for the `ws:` form: the writer of a link and the reader of it
# are in different processes and the writer's directory listing is not available to the reader.
#
# THE TRADE, STATED: `[[vexa]]`, written lowercase for a company that has a page, is read as a
# document reference and is not offered as a missing name. That costs one page, offered again the
# next time the name is written the way a name is written — against a phase that asks for a page
# called "Structure" on every turn that links a document.
_DOC_STEM = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")
_FILE_EXT = re.compile(r"\.[a-z0-9]{1,5}$", re.I)
_DOC_SKIP_DIRS = {"node_modules", "__pycache__", "venv"}
_DOC_LIMIT = 4000


def is_document_ref(target: str) -> bool:
    """Is this ``[[target]]`` a link to a document rather than a name? Shape only, no lookup."""
    t = str(target or "").strip()
    if t.lower().startswith("ws:"):
        t = t.split("/", 1)[-1].strip()      # ws:<workspace-id>/<target> — the target half is the name
    if not t:
        return False
    if "/" in t or _FILE_EXT.search(t):
        return True
    return bool(_DOC_STEM.match(t))


def workspace_docs(root) -> set:
    """The slug of every DOCUMENT page in a workspace — its ``.md`` files outside ``kg/entities/``.

    A document is a page, so "does this name already have a page here" has to be asked of the whole
    workspace and not only of the entity tree. Bounded on purpose — hidden and vendored directories
    are pruned and the walk stops at ``_DOC_LIMIT`` files — because this runs on every entity write,
    and a workspace with a repository checked into it must not turn one upsert into a tree scan."""
    out: set = set()

    def skip(rel: str) -> bool:
        name = rel.rsplit("/", 1)[-1]
        return name.startswith(".") or name in _DOC_SKIP_DIRS or rel == ENTITIES_DIR

    seen = 0
    # by descriptor, following no link (``workspace_paths.walk_files_inside``): a linked folder is not
    # entered and a linked page is not a page of this workspace
    for rel in _wp.walk_files_inside(root, skip_dir=skip):
        f = rel.rsplit("/", 1)[-1]
        if not f.endswith(".md"):
            continue
        seen += 1
        if seen > _DOC_LIMIT:
            return out
        out.add(slugify(f[:-3]))
    out.discard("")
    return out


def _mount_roots(root, mounts) -> list:
    """The OTHER mounted workspace roots, resolved and de-duplicated."""
    here = Path(root)
    try:
        here = here.resolve()
    except OSError:
        pass
    out: list = []
    for m in mounts or []:
        if not isinstance(m, dict):
            continue
        raw = str(m.get("path") or "")
        if not raw:
            continue
        p = Path(raw)
        try:
            p = p.resolve()
        except OSError:
            continue
        if p == here or p in out or not p.is_dir():
            continue
        out.append(p)
    return out


def classify_links(root, names, *, mounts=None) -> tuple[list[str], list[str], list[str]]:
    """``(resolved, missing, documents)`` for the ``[[wikilinks]]`` a page carries.

    ``missing`` is the only one that asks anybody for anything: names with no page in any mounted
    workspace, RETURNED and never auto-created — a page minted from a name with no facts behind it
    is the invention decision 24.5 forbids, and the kg-links rule already says a wikilink with no
    page renders as an inert "not found" chip. The caller upserts them with their own source; the
    tool result says so in words.

    ``documents`` never reaches it. A document link is a reference the turn made on purpose, not a
    name it forgot to page, and it is reported separately rather than dropped silently so that a
    broken one stays findable.

    EVERY MOUNTED WORKSPACE ANSWERS, not only this one — proposing a page for a name the reader can
    already open elsewhere is how one subject ends up with two pages on two desks."""
    roots = [Path(root)] + _mount_roots(root, mounts)
    pages: set = set()
    for r in roots:
        try:
            pages |= known_slugs(r) | workspace_docs(r)
        except OSError:
            continue
    resolved, missing, documents = [], [], []
    for n in names:
        slug = slugify(n)
        if is_document_ref(n):
            documents.append(n)
            if slug and slug in pages:
                resolved.append(n)
            continue
        (resolved if slug and slug in pages else missing).append(n)
    return resolved, missing, documents


def resolve_links(root, names, *, mounts=None) -> tuple[list[str], list[str]]:
    """``(resolved, unresolved)`` — the two halves ``classify_links`` was split out of, for a caller
    that asks only whether a link points at a page yet."""
    resolved, missing, _documents = classify_links(root, names, mounts=mounts)
    return resolved, missing


def _today(today: str | None) -> str:
    return today or _dt.date.today().isoformat()


# ── cross-workspace links (PRD decision 26.3) ────────────────────────────────────────────────────
#
# The agent mounts several workspaces at once and writes about a person who has a page in one of the
# others. Written as `[[Nora Quill]]` that link resolves by TITLE, in whichever mount the reader
# searches first, and it dies the moment either workspace is renamed. Written as
# `[[ws:<workspace-id>/<entity-id>]]` it is two ids, and ids do not move.
#
# The agent is TOLD this rule (worker/engine.kg_links_preamble) and it is also DONE here, on the way
# to disk. Both, deliberately: a rule the model follows most of the time plus a rewrite that is
# always right beats either alone, and the rewrite is the half that can be tested.


def _elsewhere_index(root, mounts) -> dict:
    """``{entity slug: workspace id}`` for every mounted workspace EXCEPT this one.

    Skips a mount with no identity file rather than raising: a workspace the migration has not
    reached is one that cannot yet be linked to by id, and a turn must still be able to write."""
    from workspaces.shared.links import entity_slug_index
    from workspaces.shared.workspace_id import workspace_id_of

    here = Path(root).resolve()
    out: dict = {}
    for m in mounts or []:
        if not isinstance(m, dict):
            continue
        raw = str(m.get("path") or "")
        if not raw:
            continue
        p = Path(raw).resolve()
        if p == here or not p.is_dir():
            continue
        wid = m.get("id") or workspace_id_of(p)
        if not wid:
            continue
        for slug, w in entity_slug_index(p, workspace_id=str(wid)).items():
            out.setdefault(slug, w)
    return out


def _rewrite_links(root, facts, *, name: str, mounts) -> tuple[list, list]:
    """``(facts, rewrites)`` — the facts with cross-workspace links in id form."""
    elsewhere = _elsewhere_index(root, mounts)
    if not elsewhere:
        return list(facts), []
    from workspaces.shared.links import rewrite_cross_workspace

    here = known_slugs(root) | {slugify(name)}   # the page being written counts as HERE, before it exists
    out, all_rewrites = [], []
    for f in facts:
        text, rewrites = rewrite_cross_workspace(f, here=here, elsewhere=elsewhere)
        out.append(text)
        all_rewrites += rewrites
    return out, all_rewrites


# ── dated facts (PRD decision 31 §3) ─────────────────────────────────────────────────────────────
#
# A meeting page carries WHEN, in frontmatter, so that the desk README's `Now` section and the
# timeline read the same fact instead of two descriptions of it (`shared/desk_now.py` is the
# reader). Three keys, closed set, ISO-8601 UTC. A closed set on purpose: an open one turns
# frontmatter into a scratchpad, and the value of these is that a reader knows what it will find.
DATE_FIELDS = ("scheduled_at", "held_at", "report_delivered_at", "due_at")


def _as_iso(value) -> str:
    """ISO-8601 `Z` from an epoch or an ISO string; "" for anything else.

    Naive strings are UTC: every timestamp this system writes is UTC, and guessing local would move
    a meeting by hours on a host whose clock is not the deployment's, silently.
    """
    import datetime as _dt
    if value in (None, "", []):
        return ""
    if isinstance(value, (int, float)):
        dt = _dt.datetime.fromtimestamp(float(value), _dt.timezone.utc)
    else:
        text = str(value).strip()
        try:
            dt = _dt.datetime.fromtimestamp(float(text), _dt.timezone.utc)
        except ValueError:
            try:
                dt = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return ""
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=_dt.timezone.utc)
    return dt.astimezone(_dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _dated(dates) -> dict:
    """The whitelisted, normalised subset of what a caller passed. Anything else is dropped."""
    if not isinstance(dates, dict):
        return {}
    out = {}
    for key in DATE_FIELDS:
        iso = _as_iso(dates.get(key))
        if iso:
            out[key] = iso
    return out


# ── the card (PRD decision 24.6) ─────────────────────────────────────────────────────────────────
#
# Founder, 2026-09-02, on a page this tool had just made — a title, a date, one bullet:
# *"where is this format coming from? this is flat — not what we want."*
#
# It was flat because the writer only ever knew how to APPEND. A page assembled by appending is a
# log with a heading, and a log answers "what happened on the 2nd", which is not the question anyone
# opens a person's page to ask. The templates in `kg/templates/` have always described the right
# thing — a summary, sections for what it is and how it relates, the web of links — and nothing
# rendered them, so the shape lived in a file the agent was told to copy by hand and therefore did
# not. This module now renders that shape, and the log moves to `## Timeline` where a log belongs.
#
# The templates stay the human-readable statement of the shape; these maps are the executable one,
# and `test_card_shape_matches_the_templates` is what keeps them from drifting apart.

CARD_SECTIONS = {
    "person":   ("Role and organisation", "What they care about", "How we relate"),
    "company":  ("What it is", "People", "Our relationship"),
    "meeting":  ("When and who", "Decided", "Committed"),
    "project":  ("What it is", "Who", "Status"),
    "decision": ("What was decided", "Why", "What it changes"),
}

# Every card ends the same way, whatever it is about: who it touches, where it came from, what we
# still do not know, and the log. The order is deliberate — the reader wants the web before the
# provenance, and the provenance before the history.
TAIL_SECTIONS = ("Connected", "Sources", "Open questions", "Timeline")

# THE FIELD → SECTION MAP. This is what lets the model file a fact in place instead of dropping it
# at the bottom: it passes `fields={"role": "Chairs the TSC"}` and the sentence lands under *Role
# and organisation*, on this kind of page, without the model knowing the section names at all. The
# tool description is generated from this map (`tool_sections_text`), so the two cannot disagree.
FIELD_SECTION = {
    "person":   {"role": "Role and organisation", "company": "Role and organisation",
                 "cares_about": "What they care about", "relationship": "How we relate"},
    "company":  {"what": "What it is", "people": "People", "relationship": "Our relationship"},
    "meeting":  {"when": "When and who", "who": "When and who", "participants": "When and who",
                 "decided": "Decided", "committed": "Committed"},
    "project":  {"what": "What it is", "who": "Who", "status": "Status"},
    "decision": {"what": "What was decided", "why": "Why", "changes": "What it changes"},
}

# A label is worth writing only when the section does not already say what the line is. Under
# *People* a bullet reading "Person: [[Jane]]" says "person" twice; under *Role and organisation*
# "Company: [[Acme]]" earns its label because the section holds two different kinds of line.
FIELD_LABEL = {"role": "Role", "company": "Company", "cares_about": "Cares about",
               "relationship": "Relationship"}

# WHICH FIELDS ARE ALSO EDGES, and what the edge says from each end. Naming a person's `company` is
# the commonest way a graph gets half-built: their page links out, the company's page never learns
# it has an employee, and the web only works in the direction somebody happened to be writing.
# `(from this page, from the other page)`.
FIELD_LINKS = {
    "person":   {"company": ("works at", "works here")},
    "company":  {"people": ("works here", "works at")},
    "meeting":  {"participants": ("attendee", "attended"), "who": ("attendee", "attended")},
    "project":  {"who": ("works on this", "works on")},
    "decision": {},
}

_RECIPROCAL = {"works at": "works here", "works here": "works at",
               "attendee": "attended", "attended": "attendee",
               "owns": "owned by", "owned by": "owns",
               "part of": "includes", "includes": "part of",
               "decided in": "decided", "decided": "decided in"}

_H2 = re.compile(r"^##\s(.+)$")      # group(1) is .strip()ped by every reader
_H3 = re.compile(r"^###\s+(.+?)\s*$")
_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def sections_for(kind: str) -> tuple:
    return CARD_SECTIONS.get(kind, ())


def tool_sections_text() -> str:
    """The sections, per kind, as the tool description states them.

    Generated rather than written out, because a tool description that lists sections the renderer
    does not have is worse than one that lists none: the model files a fact into a heading that then
    silently becomes an 'extra' section nobody reads."""
    lines = []
    for kind in KINDS:
        fields = ", ".join(sorted(FIELD_SECTION.get(kind, {})))
        lines.append(f"- {kind}: " + " · ".join(CARD_SECTIONS[kind]) + f"  (fields: {fields})")
    return "\n".join(lines)


def tool_connection_text() -> str:
    """The `connections` shape, as the tool description must state it.

    Generated for exactly the reason `tool_sections_text` is, and now with an incident behind it:
    the writer is here, the description an agent reads is in another tree (the `entity_upsert` body
    schema in `core/agent/control_plane/bodies.py`), and a description that leaves the shape unstated is how a
    live agent came to send `{"from": …, "type": …}` and get a 500 (Vexa-ai/vexa#1589). Derived from
    `CONNECTION_KEYS` so the sentence cannot outlive the vocabulary it describes."""
    return ('- `connections` — `["Acme"]` or `[{"name": "Acme", "relation": "works at"}]`: a bare '
            'string, or an object whose `name` is the OTHER page, `relation` what the edge means '
            'from HERE, `reverse` what it means from THERE (both optional).\n'
            "- The keys read are " + ", ".join(f"`{k}`" for k in CONNECTION_KEYS) + " and no "
            "others: an unknown key is refused by name, never ignored, so a relation you wrote is "
            "either recorded or handed back to you.")


class Card:
    """A parsed entity page, kept as RAW LINES.

    ⚠ THE FIRST VERSION OF THIS PARSED A PAGE INTO A MODEL AND RE-RENDERED THE WHOLE THING, and on a
    page a human had written that lost things nobody agreed to lose (F98, found by round-tripping
    real pages): paragraphs collapsed into one line, blank lines between them vanished, and a `##`
    *inside a code fence* was promoted to a real heading — which silently cut the fence in half and
    made everything after it a section. A tool that rewrites what it did not write is a tool people
    stop letting near their notes, and the damage is invisible until someone opens the page.

    So the page is a HEAD plus a list of BLOCKS, each holding the exact source lines of one `##`
    section, and rendering is a join. Nothing outside the sections this tool owns is ever
    regenerated: `render(parse(x)) == x`, byte for byte, for any page — which is a property test
    (`test_render_of_parse_is_the_identity_on_arbitrary_markdown`), not a claim.

    Lines are split on `"\\n"` rather than with `splitlines()` on purpose: `splitlines()` cannot tell
    `"a\\nb"` from `"a\\nb\\n"`, and a renderer that adds or drops the final newline of every page it
    touches makes a diff out of nothing."""

    __slots__ = ("head", "blocks", "was_flat")

    def __init__(self):
        self.head: list = []          # raw lines before the first heading this tool can see
        self.blocks: list = []        # [[name, [raw lines, heading first]], …]
        self.was_flat = False

    # ── reading ──────────────────────────────────────────────────────────────────────────────────

    def index(self, name: str) -> int:
        want = (name or "").strip().lower()
        for i, (head, _lines) in enumerate(self.blocks):
            if head.strip().lower() == want:
                return i
        return -1

    def content(self, name: str) -> list:
        """The section's lines WITHOUT its heading — what a reader of that section sees."""
        i = self.index(name)
        return self.blocks[i][1][1:] if i >= 0 else []

    @property
    def title(self) -> str:
        for line in self.head:
            if line.startswith("# "):
                return line[2:].strip()
        return ""

    @title.setter
    def title(self, value: str) -> None:
        for i, line in enumerate(self.head):
            if line.startswith("# "):
                self.head[i] = f"# {value}"
                return
        self.head = ["", f"# {value}", ""] if self.head else ["", f"# {value}", ""]

    @property
    def summary(self) -> str:
        seen_title = False
        for line in self.head:
            if line.startswith("# ") and not seen_title:
                seen_title = True
                continue
            if seen_title and line.strip():
                return line.strip()
        return ""

    @summary.setter
    def summary(self, value: str) -> None:
        if self.summary or not value.strip():
            return
        for i, line in enumerate(self.head):
            if line.startswith("# "):
                self.head[i + 1:i + 1] = ["", value.strip()]
                return
        self.head += ["", value.strip()]

    # ── writing, only into sections this tool owns ───────────────────────────────────────────────

    def ensure(self, name: str, at: int = -1) -> int:
        i = self.index(name)
        if i >= 0:
            return i
        # heading · the blank under it · the blank that separates it from whatever comes next. A
        # block owns its own trailing blank, otherwise the first bullet appended to a section welds
        # the NEXT heading onto it — which is what the first version of this did.
        block = [name, [f"## {name}", "", ""]]
        at = len(self.blocks) if at < 0 or at > len(self.blocks) else at
        self.blocks.insert(at, block)
        return at

    def _has(self, lines, line: str) -> bool:
        want = _normalise(_SOURCE_SUFFIX.sub("", line.lstrip("-* ")))
        return any(_normalise(_SOURCE_SUFFIX.sub("", l.lstrip("-* "))) == want
                   for l in lines if l.strip())

    def place(self, name: str) -> int:
        """The index of an owned section, creating it in CANONICAL order if it is missing.

        `ensure` appends, which is right for a caller that has already worked out where the section
        goes and wrong for everyone else: `link_back` reached a page whose `## Connected` did not
        exist yet and appended it after `## Sources`. A tail section knows where it belongs."""
        i = self.index(name)
        if i >= 0 or name not in TAIL_SECTIONS:
            return self.ensure(name)
        n = TAIL_SECTIONS.index(name)
        at = len(self.blocks)
        for later in TAIL_SECTIONS[n + 1:]:
            j = self.index(later)
            if j >= 0:
                at = min(at, j)
        return self.ensure(name, at)

    def add(self, name: str, line: str) -> bool:
        """Append a bullet to one owned section unless the page already carries that fact."""
        line = line.strip()
        if not line:
            return False
        i = self.place(name)
        lines = self.blocks[i][1]
        if name == 'Connected':
            wanted = _connection_bullet(line)
            if wanted:
                target, relation = wanted
                matches = [(j, _connection_bullet(old)) for j, old in enumerate(lines[1:], 1)]
                matches = [(j, edge) for j, edge in matches if edge and slugify(edge[0]) == slugify(target)]
                if not relation and any(edge[1] for _, edge in matches):
                    empty = [j for j, edge in matches if not edge[1]]
                    for j in reversed(empty):
                        del lines[j]
                    return bool(empty)
                # A relationless duplicate adds no information. Keep distinct stated relations.
                same = [(j, edge) for j, edge in matches if not edge[1] or not relation or edge[1].casefold() == relation.casefold()]
                if same:
                    chosen = next((edge for _, edge in same if edge[1]), (target, relation))
                    if relation:
                        chosen = (target, relation)
                    canonical = _chip(*chosen)
                    first = same[0][0]
                    changed = lines[first] != canonical or len(same) > 1
                    lines[first] = canonical
                    for j, _ in reversed(same[1:]):
                        del lines[j]
                    return changed
        if self._has(lines[1:], line):
            return False
        _append_in_block(lines, line if line.startswith("-") else f"- {line}")
        return True

    def set_section(self, name: str, content: list) -> bool:
        """Replace one owned section's content. Only ``## Sources`` uses this — it is derived from
        frontmatter, so it is the one section whose body is not something anybody typed."""
        i = self.place(name)
        want = [f"## {name}", ""] + list(content) + [""]
        if self.blocks[i][1] == want:
            return False
        self.blocks[i][1] = want
        return True

    def add_timeline(self, day: str, line: str) -> bool:
        line = line if line.startswith("-") else f"- {line}"
        i = self.ensure("Timeline")
        lines = self.blocks[i][1]
        if self._has(lines[1:], line):
            return False
        head = f"### {day}"
        for j, l in enumerate(lines):
            if l.strip() == head:
                end = j + 1
                while end < len(lines) and not lines[end].startswith("### "):
                    end += 1
                while end > j + 1 and not lines[end - 1].strip():
                    end -= 1
                lines.insert(end, line)
                return True
        _append_in_block(lines, head, "", line)
        return True


def _append_in_block(lines: list, *new: str) -> None:
    """Append inside a section, BEFORE its trailing blank lines — so the blank line that separates
    it from the next section stays where it is instead of migrating to the middle.

    The blank line immediately AFTER a heading is never consumed: on an empty section it is the only
    blank there is, and eating it renders `## What they care about` with the first bullet welded to
    it, which is not the shape every other section on the page has."""
    floor = 2 if len(lines) > 1 and not lines[1].strip() else 1
    end = len(lines)
    while end > floor and not lines[end - 1].strip():
        end -= 1
    lines[end:end] = list(new)


# ── fences and comments are OPAQUE ───────────────────────────────────────────────────────────────
#
# F98's third mangle: a `## Setup` inside a ```markdown fence became a real heading, which cut the
# fence in half and turned the rest of the page into sections. Everything between the fence markers
# is text ABOUT markdown, never markdown, and the same goes for an HTML comment — the seed's own
# templates carry `<!-- the web: link every entity … -->` with prose inside it.
_FENCE_OPEN = re.compile(r"^\s{0,3}(```+|~~~+)")


def _opaque_mask(lines) -> list:
    """[bool] per line — True where a heading must NOT be recognised."""
    mask, fence, comment = [], "", False
    for line in lines:
        if fence:
            mask.append(True)
            if line.strip().startswith(fence):
                fence = ""
            continue
        if comment:
            mask.append(True)
            if "-->" in line:
                comment = False
            continue
        m = _FENCE_OPEN.match(line)
        if m:
            fence = m.group(1)[:3]
            mask.append(True)
            continue
        stripped = line.strip()
        if stripped.startswith("<!--"):
            mask.append(True)
            comment = "-->" not in stripped[4:]
            continue
        mask.append(False)
    return mask


def parse_card(body: str) -> Card:
    """Read any page — a card, a flat log, or something a human wrote — into head + blocks.

    Every line is kept exactly as it arrived. A top-level `## 2026-09-02` is the OLD FLAT SHAPE and
    is only NOTED here (`was_flat`); the move into `## Timeline` happens in `migrate_flat`, which
    the write path calls, so parsing stays a pure read and the round trip stays an identity."""
    card = Card()
    lines = (body or "").split("\n")
    mask = _opaque_mask(lines)
    current = None
    for line, opaque in zip(lines, mask):
        m = _H2.match(line) if not opaque else None
        if m:
            name = m.group(1).strip()
            if _ISO_DAY.match(name):
                card.was_flat = True
            current = [name, [line]]
            card.blocks.append(current)
            continue
        (current[1] if current is not None else card.head).append(line)
    if not card.blocks:
        card.was_flat = True                     # a bare page is as flat as a logged one
    return card


def render_card(card: Card, kind: str = "", fm: "list | None" = None) -> str:
    """head + every block, verbatim. ``kind`` is accepted and unused: the SHAPE is applied by
    ``ensure_card_shape`` on the write path, never by rendering, because a renderer that also
    reshapes cannot be an identity and this one has to be."""
    body = "\n".join(card.head + [l for _name, lines in card.blocks for l in lines])
    if fm is None:
        return body
    return "---\n" + "\n".join(fm) + "\n---\n" + body


def migrate_flat(card: Card) -> bool:
    """Move top-level `## <date>` sections into `## Timeline` as `### <date>`. The flat shape the
    founder rejected, converted on touch — for both reasons a page can be flat: this tool wrote it
    before today, or a person typed it."""
    dated = [(i, name, lines) for i, (name, lines) in enumerate(card.blocks) if _ISO_DAY.match(name)]
    if not dated:
        return False
    for i, _n, _l in reversed(dated):
        card.blocks.pop(i)
    t = card.ensure("Timeline")
    for _i, name, lines in dated:
        content = [l for l in lines[1:] if l.strip()]
        _append_in_block(card.blocks[t][1], f"### {name}", "", *content)
    return True


def template_sections(kind: str, text: str) -> "tuple | None":
    """THE KIND SECTIONS A COMPANY TEMPLATE DECLARES, in its order — or ``None`` when ``text`` is not
    a template this writer can create a card from.

    The company's templates (`_global/kg/templates/<kind>.md`, written by the deployment's admin
    account, founder ruling 2026-10-11) may ADD sections and reorder the kind's own; they may not
    drop one the field map files into (``CARD_SECTIONS``) nor any tail section, because a field
    whose section is gone has nowhere to land. Anything short of that is not a shape and the caller
    falls back to the baked one — a bad edit to a template can never break note creation.

    Headings inside a fence or an HTML comment are text, not sections (``_opaque_mask``)."""
    kind = (kind or "").strip().lower()
    if kind not in CARD_SECTIONS:
        return None
    fm, body = split_frontmatter(text or "")
    if (_fm_get(fm, "template") or "").strip().lower() != "true":
        return None
    if (_fm_get(fm, "type") or "").strip().lower() != kind:
        return None
    lines = (body or "").split("\n")
    mask = _opaque_mask(lines)
    heads = []
    for line, opaque in zip(lines, mask):
        m = _H2.match(line) if not opaque else None
        if m:
            name = m.group(1).strip()
            if name and name not in heads:
                heads.append(name)
    if any(h not in heads for h in CARD_SECTIONS[kind]) or any(t not in heads for t in TAIL_SECTIONS):
        return None
    return tuple(h for h in heads if h not in TAIL_SECTIONS)


def ensure_card_shape(card: Card, kind: str, sections: "tuple | None" = None) -> None:
    """Put the sections this tool owns where they belong, WITHOUT moving anything else.

    A missing kind-section lands after the last kind-section that precedes it; a missing tail
    section lands before the first tail section that follows it, else at the end. Sections a human
    wrote are never reordered — the card is imposed around their page, not over it.

    ``sections`` is the company template's own list for this kind (``template_sections``); absent,
    the baked ``CARD_SECTIONS``."""
    named = list(sections if sections else CARD_SECTIONS.get(kind, ()))
    for n, head in enumerate(named):
        if card.index(head) >= 0:
            continue
        at = 0
        for earlier in named[:n]:
            j = card.index(earlier)
            if j >= 0:
                at = j + 1
        card.ensure(head, at)
    for head in TAIL_SECTIONS:
        card.place(head)


def drop_empty_tail(card: Card) -> None:
    """A `## Timeline` that has never had an entry helps nobody. Kind sections stay even when empty
    — the heading is how the next turn knows where the fact it just learned goes."""
    for head in TAIL_SECTIONS:
        i = card.index(head)
        if i >= 0 and not any(l.strip() for l in card.blocks[i][1][1:]):
            card.blocks.pop(i)


def find_entity(root, name: str) -> "tuple[str, str] | None":
    """`(kind, relative path)` of an existing page for this name, anywhere under `kg/entities/`."""
    slug = slugify(name)
    if not slug:
        return None
    for kind in KINDS:
        rel = f"{ENTITIES_DIR}/{kind}/{slug}.md"
        if _wp.read_text_inside(root, rel) is not None:   # nofollow: a linked page is not "here"
            return kind, rel
    return None


def connection_name(value: str) -> str:
    """Accept one entity, with optional wiki syntax; never invent identities from prose."""
    name = str(value).strip()
    while name.startswith('[[') and name.endswith(']]'):
        name = name[2:-2].strip()
    name = name.split('|', 1)[0].strip()
    if not name or any(c in name for c in '[];\n\r'):
        raise EntityMalformed('Connection name must identify one page. Pass separate people as separate list entries, not a combined name.')
    return name


_NAME_SPLIT = re.compile(r"[;,/\n]|&|\band\b|\bwith\b|\bplus\b")


def _capitalised(token: str) -> bool:
    return bool(token) and (token[0].isupper() or token[0].isdigit())


def field_link_names(value: str) -> list[str]:
    """The pages a LINK FIELD's value names (`who`, `company`, `participants`, `people`).

    A field is prose: "Alex Example (GitHub handle); maintained by Dmitry Grankin" is a fine line
    for a page, and it names two people. Taking the whole sentence as one page name refused it
    (`Connection name must identify one page`, Vexa-ai/vexa#1783) and made the agent strip its own
    write-back down to one name. So: `[[wikilinks]]` decide when there are any; otherwise a value
    that is itself one name (one word, or up to five capitalised words) is that name; otherwise the
    value is split at `; , / & and with plus`, parentheticals dropped, and each part's trailing run
    of capitalised words ("maintained by Dmitry Grankin" → Dmitry Grankin) is a name. A part with no
    such run names nobody — the line is still filed as written, it just links nothing."""
    text = str(value or "").strip()
    links = wikilinks([text])
    if links:
        return links
    words = text.split()
    if words and (len(words) == 1 or (len(words) <= 5 and all(_capitalised(w) for w in words))):
        try:
            return [connection_name(text)]
        except EntityMalformed:
            pass
    names, seen = [], set()
    for part in _NAME_SPLIT.split(re.sub(r"\([^)]*\)", " ", text)):
        run = []
        for tok in reversed(part.split()):
            tok = tok.strip(".:!?\"'")
            if not _capitalised(tok):
                break
            run.insert(0, tok)
        if not 1 <= len(run) <= 5:
            continue
        try:
            name = connection_name(" ".join(run))
        except EntityMalformed:
            continue
        if name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return names


def _connection_bullet(line):
    match = re.fullmatch(r'\s*[-*]\s+(\[\[.*\]\])(?:\s+—\s+(.+))?\s*', line)
    if not match:
        return None
    try:
        return connection_name(match[1]), (match[2] or '').strip()
    except EntityMalformed:
        return None


_WS_LINK = re.compile(r"\A[a-z]+:[^/\s]+/(.+)\Z")


def _target_key(name: str) -> str:
    """One key per page a chip names, whichever spelling it uses: `[[Ada Lovelace]]` and
    `[[ws:<id>/ada-lovelace]]` are the same page."""
    m = _WS_LINK.match(str(name or "").strip())
    return slugify(m.group(1) if m else name)


def dedupe_connected(card) -> bool:
    """ONE CHIP PER PAGE in `## Connected` (a real workspace, 2026-10-14: a project page listed four
    people twice after parallel writes, one spelling by name and one by id). The first chip for a
    page stays where it is; a later one adds its relation if the first had none and is removed."""
    i = card.index("Connected")
    if i < 0:
        return False
    lines = card.blocks[i][1]
    first: dict = {}
    drop: list = []
    changed = False
    for j, line in enumerate(lines[1:], 1):
        edge = _connection_bullet(line)
        if not edge:
            continue
        key = (_target_key(edge[0]), (edge[1] or "").casefold())
        bare = (_target_key(edge[0]), "")
        if key in first:
            drop.append(j)
            continue
        if edge[1] and bare in first:
            # the relationless chip for this page gives way to the one that says how they relate
            k = first.pop(bare)
            lines[k] = line
            drop.append(j)
            first[key] = k
            changed = True
            continue
        if not edge[1] and any(t == bare[0] for t, _r in first):
            drop.append(j)
            continue
        first[key] = j
    for j in sorted(drop, reverse=True):
        del lines[j]
    return changed or bool(drop)


def _chip(name: str, relation: str) -> str:
    name = connection_name(name)
    rel = (relation or "").strip()
    return f"- [[{name}]] — {rel}" if rel else f"- [[{name}]]"


def plan_link_back(root, target_name: str, from_name: str, relation: str) -> "tuple[str, str] | None":
    """`(relative path, the page's full new text)` for the reciprocal chip — or None for nothing to do.

    COMPUTED, NOT WRITTEN, and the split is the fix for Vexa-ai/vexa#1589. This runs inside a loop
    that could still refuse the call, over pages the call does not own; writing here meant a
    neighbour ended up carrying a link back to a page the same call then failed to write, with no
    message and no way to notice. `upsert_entity` performs every plan at the bottom, after the last
    thing that can say no.

    Only onto a page that already exists. Minting one from a name with no facts behind it is the
    invention decision 24.5 forbids — the caller gets it back in `links_missing` instead, and the
    edge completes the moment that page is written for a real reason.

    It adds ONE bullet to ONE section it owns. The rest of that page — someone else's page, which
    this call is only passing through — comes back out byte for byte."""
    hit = find_entity(root, target_name)
    if not hit:
        return None
    kind, rel = hit
    text = _wp.read_text_inside(root, rel)   # nofollow: never read a neighbour page through a link
    if text is None:
        return None
    fm, body = split_frontmatter(text)
    card = parse_card(body)
    if not card.title:
        card.title = _fm_get(fm, "title") or target_name
    added = card.add("Connected", _chip(from_name, relation))
    if not (dedupe_connected(card) or added):
        return None
    return rel, render_card(card, kind, fm)


def link_back(root, target_name: str, from_name: str, relation: str) -> "str | None":
    """`plan_link_back` and then do it. The one-shot spelling, for a caller writing a single edge."""
    plan = plan_link_back(root, target_name, from_name, relation)
    if not plan:
        return None
    rel, text = plan
    _wp.write_text_inside(root, rel, text)    # nofollow: never into another tree through a link
    return rel


def _as_lines(value) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value).strip()] if str(value).strip() else []


# THE WHOLE VOCABULARY OF A CONNECTION, written where the writer reads it rather than where a
# caller might guess it. `name` is the other page; `relation` is what the edge says from HERE;
# `reverse` is what it says from THERE, defaulted through `_RECIPROCAL` when omitted.
CONNECTION_KEYS = ("name", "relation", "reverse")
_CONNECTION_SHAPE = ('a connection is `"Acme"` or `{"name": "Acme", "relation": "works at"}` — '
                     '`name` (or the bare string) is the page this one links TO, `relation` and '
                     '`reverse` are optional and say what the edge means from each end. The keys '
                     'read are ' + ", ".join(CONNECTION_KEYS) + ", and no others")


def _connection_list(connections) -> list[dict]:
    """Every entry checked and normalised BEFORE the caller's first byte is written.

    Two properties, and both were bought with an outage. (1) It runs at the TOP of `upsert_entity`,
    not in the loop that writes, so an entry the writer cannot read costs the caller a message and
    no files. (2) An unknown key is refused BY NAME rather than dropped: a caller that sent
    `{"name": "Acme", "type": "works_at"}` and got a 200 back would believe it had recorded a
    relation this writer never looked at — the plausible-success failure, which is the expensive
    one to find. Vexa-ai/vexa#1589."""
    if isinstance(connections, (str, bytes, dict)):
        connections = [connections]
    try:
        items = list(connections or ())
    except TypeError:
        raise EntityMalformed(f"connections must be a list — {_CONNECTION_SHAPE}") from None
    out: list[dict] = []
    for i, c in enumerate(items):
        where = f"connections[{i}]"
        if isinstance(c, dict):
            unknown = [k for k in c if k not in CONNECTION_KEYS]
            if unknown:
                raise EntityMalformed(
                    f"{where} carries {', '.join(sorted(map(str, unknown)))}, which this tool does "
                    f"not read, so the edge you meant would be lost in silence — {_CONNECTION_SHAPE}")
            name = str(c.get("name") or "").strip()
            if not name:
                sent = ", ".join(sorted(map(str, c))) or "nothing"
                raise EntityMalformed(
                    f"{where} has no name (you sent {sent}) — {_CONNECTION_SHAPE}")
            entry = {"name": name,
                     "relation": str(c.get("relation") or "").strip(),
                     "reverse": str(c.get("reverse") or "").strip(),
                     # A `reverse` the CALLER supplied is not the same as one this module appended
                     # for a field-edge: the second already put the chip on this page, so repeating
                     # it here would double the bullet. The flag carries that distinction, which
                     # used to be spelled `"reverse" in c` in the middle of the writing loop.
                     "explicit_reverse": "reverse" in c}
        else:
            name = str(c if c is not None else "").strip()
            if not name:
                raise EntityMalformed(f"{where} is empty — {_CONNECTION_SHAPE}")
            entry = {"name": name, "relation": "", "reverse": "", "explicit_reverse": False}
        entry["name"] = connection_name(entry["name"])
        if not slugify(entry["name"]):
            raise EntityMalformed(
                f"{where} names {entry['name']!r}, which leaves nothing to file it under — "
                f"{_CONNECTION_SHAPE}")
        out.append(entry)
    return out


def _sourced(line: str, src: str) -> str:
    """One bullet, attributed exactly once.

    THE ATTRIBUTION IS THIS MODULE'S, not the caller's. `## Sources` and the `sources:` frontmatter
    are both derived from the `source` ARGUMENT, so a `— source: …` a caller typed inside the
    sentence reaches neither of them — and appending ours after theirs printed the clause on the
    line twice. Strip what they wrote, stamp ours: the gate is `source=`, the tool description says
    so, and a fact that arrives already attributed loses nothing it was ever going to keep
    (Vexa-ai/vexa#1589)."""
    return f"{_SOURCE_SUFFIX.sub('', str(line)).rstrip()} — source: {src}"


def upsert_entity(root, kind: str, name: str, facts=(), source: str = "", *,
                  today: str | None = None, aliases=(), mounts=None, dates=None,
                  summary: str = "", fields=None, section: str = "",
                  connections=(), open_questions=(), template: str = "") -> dict:
    """Create or update ``kg/entities/<kind>/<slug>.md`` AS A CARD (PRD decision 24.6).

    ``template`` is the COMPANY's template for this kind (`_global/kg/templates/<kind>.md`) when the
    caller holds one. A NEW card takes its sections from it — added ones included, in its order —
    and ``section=`` may name any of them; an existing page is never reshaped. A template that is
    not a valid shape (``template_sections``) is ignored and the baked shape is used.

    The page is always parsed and re-rendered, never appended to, and that one decision carries the
    migration: a flat page — the shape the founder rejected, a title and a stack of dated bullets —
    parses into a card whose entries are all in `Timeline`, and rendering it produces the sections.
    Nothing has to remember to migrate anything.

    WHERE A FACT GOES:
      * ``fields`` — ``{"role": "Chairs the TSC"}`` — lands in the section this kind maps that field
        to (``FIELD_SECTION``), which is how the model files in place without knowing the headings.
        A field that is also an edge (``FIELD_LINKS``) additionally writes a ``## Connected`` chip
        HERE and the reciprocal chip on the other page.
      * ``facts`` — plain sentences — land in ``section=`` when it names one of this kind's
        sections, and in ``## Timeline`` under today when it does not. Timeline is the log; it is
        the fallback on purpose, so an unfiled fact is still kept and still dated.
      * ``connections`` — ``["Acme"]`` or ``[{"name": "Acme", "relation": "works at"}]`` — chips,
        both ways. ``name`` (or the bare string) is the OTHER page; ``relation`` and ``reverse``
        say what the edge means from each end and are optional. Those three keys are the whole
        vocabulary (``CONNECTION_KEYS``) and anything else is refused BY NAME, never dropped — a
        relation this writer did not read is a relation the caller believes it recorded.
      * ``open_questions`` — the gaps, on the page, where the next turn can see them.
      * ``summary`` — the one line under the title. Set only when the page has none: the first
        sentence written about something is usually the person's own, and a tool that rewrites it
        every turn is a tool people stop letting near their pages.

    Idempotent on identical facts: a bullet already on the page (by ``_normalise``, ignoring its
    source clause) is dropped, and a call whose every fact is already there writes nothing and
    reports ``changed: False``. That is what makes the forced write-back phase safe on EVERY turn.

    ``mounts`` turns on PRD decision 26.3's write rule: a ``[[Name]]`` whose page lives in ANOTHER
    mounted workspace is rewritten to ``[[ws:<workspace-id>/<entity-id>]]`` before it is stored, so
    the link survives that workspace being renamed. The home workspace always wins.

    ``dates`` records WHEN in frontmatter for the keys in ``DATE_FIELDS`` — how the desk README's
    `Now` section and the timeline stay in agreement (decision 31 §3): both read these fields,
    neither parses prose. A dates-only call is a real change and writes no entry: "the report went
    out" is a property of the meeting, not a new fact about it.
    """
    root = Path(root)
    src = str(source or "").strip()
    kind = (kind or "").strip().lower()
    facts = [str(f).strip() for f in (facts or []) if str(f).strip()]
    fields = {k: v for k, v in (fields or {}).items() if _as_lines(v)}
    # EVERY ARGUMENT IS CHECKED BEFORE A SINGLE FILE IS TOUCHED. `connections` used to be read
    # inside the loop that writes, so a malformed entry raised AFTER the reciprocal chips for the
    # entries before it had already gone onto their pages — a refused call that still changed the
    # workspace, one-sidedly, silently (Vexa-ai/vexa#1589). A refused call writes nothing.
    connections = _connection_list(connections)
    open_questions = _as_lines(open_questions)
    stamps = _dated(dates)
    body_input = bool(facts or fields or connections or open_questions or summary)
    if not body_input and not stamps:
        raise EntityRefused("nothing to record — pass the facts this turn learned, or say nothing new")
    if not src and body_input:
        # THE MESSAGE NAMES THE GATE. It used to say only "every fact needs a source", and a live
        # agent that had dutifully written `— source: …` at the end of each fact read that as a
        # contradiction and had nowhere to go: the suffix it wrote is not read, `source=` is, and
        # nothing said so (Vexa-ai/vexa#1589).
        raise EntityRefused(
            "every fact needs a source: pass `source=` — ONE argument for the whole call, a few "
            "words saying what was said or read that this came from (the meeting, the mail, the "
            "file, the person's own words), for example `source=\"2026-10-13 call with Ada "
            "Lovelace\"`, `source=\"Ada's email of 2026-10-12\"` or `source=\"notes/roadmap.md\"`. "
            "That argument is the gate and the only one: a "
            "`— source: …` written inside a fact does not satisfy it and is not read, because this "
            "tool stamps the attribution onto every bullet and onto `## Sources` itself. Split the "
            "call when the facts come from different places. A page carries only what was said or "
            "read — if you do not have a source the gap goes to kg/MISSING.md, never onto the page.")

    rel = _existing_rel_path(root, kind, name)
    path = root / rel
    # The page is read NOFOLLOW: a link planted at `kg`, `kg/entities`, the kind dir or the page
    # itself is not followed, so another tenant's page cannot be read into this one and the write
    # below replaces the link rather than writing through it. A redirected page reads as absent and
    # is recreated here, in this workspace.
    raw = _wp.read_text_inside(root, rel)
    existed = raw is not None
    fm, body = split_frontmatter(raw or "")

    # THE REWRITE HAPPENS BEFORE IDEMPOTENCY IS TESTED, and the order is load-bearing: a fact
    # re-stated next turn arrives as `[[Nora Quill]]` and is already stored as
    # `[[ws:k4m…/nora-quill]]`, so comparing the raw forms would append it a second time.
    field_lines = {f: _as_lines(v) for f, v in fields.items()}
    flat = list(facts) + [v for vals in field_lines.values() for v in vals] + open_questions
    linked = wikilinks(flat)                        # the names as the caller wrote them
    rewritten_all, cursor = [], 0
    rewritten_flat, rewrites = _rewrite_links(root, flat, name=name, mounts=mounts)
    rewritten_all = rewrites
    facts = rewritten_flat[cursor:cursor + len(facts)]
    cursor += len(facts)
    for f in list(field_lines):
        n = len(field_lines[f])
        field_lines[f] = rewritten_flat[cursor:cursor + n]
        cursor += n
    open_questions = rewritten_flat[cursor:cursor + len(open_questions)]

    resolved, unresolved, documents = classify_links(root, linked, mounts=mounts)
    if rewritten_all:
        crossed = {title for title, _ref in rewritten_all}
        resolved += [n for n in unresolved if n in crossed]
        unresolved = [n for n in unresolved if n not in crossed]
    day = _today(today)

    card = parse_card(body)
    # THE SHAPE IS APPLIED HERE, not by the renderer. `render(parse(x)) == x` has to hold for any
    # page — including one a human wrote — so reshaping cannot live on the read path (F98).
    migrated = existed and (migrate_flat(card) or card.was_flat)
    if not card.title:
        card.title = name
    # The company's shape decides a NEW card's sections; on an existing page it only widens which
    # sections `section=` may name (an added section the page already carries), never reshapes it.
    company_shape = template_sections(kind, template) if template else None
    shape = company_shape if not existed else None
    ensure_card_shape(card, kind, shape)

    if not existed:
        fm = [f"type: {kind}", f"id: {slugify(name)}", f"title: {name}",
              f"aliases: {_render_list(aliases)}", f"created: {day}",
              f"sources: {_render_list([s_ for s_ in [src] if s_])}"]
    else:
        for key, value in (("type", kind), ("id", slugify(name)), ("title", name), ("created", day)):
            if _fm_get(fm, key) is None:
                fm = _fm_set(fm, key, value)
        fm = _fm_set(fm, "aliases", _render_list(_list_field(_fm_get(fm, "aliases")) + list(aliases)))
        if src:
            fm = _fm_set(fm, "sources", _render_list(_list_field(_fm_get(fm, "sources")) + [src]))
    new_stamps = {k: v for k, v in stamps.items() if _fm_get(fm, k) != v}
    for key, value in new_stamps.items():
        fm = _fm_set(fm, key, value)

    # ── the body ─────────────────────────────────────────────────────────────────────────────────
    written, filed = 0, {}
    if summary and not card.summary:
        card.summary = summary.strip()
        written += 1

    valid = set(CARD_SECTIONS.get(kind, ())) | {h for h in (company_shape or ()) if card.index(h) >= 0}
    edges = dict(FIELD_LINKS.get(kind, {}))
    for field, values in field_lines.items():
        head = FIELD_SECTION.get(kind, {}).get(field)
        label = FIELD_LABEL.get(field)
        for value in values:
            line = f"{label}: {value}" if label else value
            target = head if head in valid else None
            landed = card.add(target, _sourced(line, src)) if target \
                else card.add_timeline(day, _sourced(line, src))
            if landed:
                written += 1
                filed[target or "Timeline"] = filed.get(target or "Timeline", 0) + 1
        if field in edges:
            here, there = edges[field]
            for value in values:
                for target_name in ([connection_name(value)] if value.strip().startswith('[[') and value.strip().endswith(']]')
                                    and value.count(']]') == value.count('[[') and ']]' not in value.strip('[]')
                                    else field_link_names(value)):
                    if card.add("Connected", _chip(target_name, here)):
                        written += 1
                    connections.append({"name": target_name, "relation": here, "reverse": there,
                                        "explicit_reverse": True})

    default = section.strip() if section.strip() in valid else ""
    for f in facts:
        landed = card.add(default, _sourced(f, src)) if default \
            else card.add_timeline(day, _sourced(f, src))
        if landed:
            written += 1
            filed[default or "Timeline"] = filed.get(default or "Timeline", 0) + 1

    for q in open_questions:
        if card.add("Open questions", q):
            written += 1

    # `## Sources` is DERIVED FROM frontmatter, so it is the one section whose body is not something
    # anybody typed and the one this tool may replace wholesale. One store, one reader.
    card.set_section("Sources", [f"- {s}" for s in _list_field(_fm_get(fm, "sources"))])

    # THE RECIPROCAL CHIPS ARE PLANNED HERE AND WRITTEN AT THE BOTTOM (Vexa-ai/vexa#1589), so that
    # every file this call touches is touched after the last thing that can refuse it.
    back_plans, seen_edges = [], set()
    for c in connections:
        target_name = c["name"]
        here = c["relation"]
        there = c["reverse"] or _RECIPROCAL.get(here.lower(), "") or kind
        if not c["explicit_reverse"]:
            if card.add("Connected", _chip(target_name, here)):
                written += 1
        key = (slugify(target_name), there)
        if key in seen_edges:
            continue
        seen_edges.add(key)
        plan = plan_link_back(root, target_name, card.title, there)
        if plan:
            back_plans.append(plan)

    # A pending back-link COUNTS AS A CHANGE. It did not before, and the consequence was quiet: the
    # chips were written and then reported under `changed: False`, so the endpoint — which commits
    # only when something changed — left another page modified in the working tree and uncommitted.
    if existed and not written and not new_stamps and not migrated and not back_plans:
        return {"path": rel, "created": False, "changed": False, "facts_written": 0,
                "already_recorded": len(facts), "links_resolved": resolved,
                "links_missing": unresolved, "links_docs": documents,
                "links_rewritten": rewritten_all,
                "kind": kind, "name": name, "dates": {}, "back_links": [],
                "migrated": False, "filed": {}}

    drop_empty_tail(card)          # a `## Timeline` that never had an entry helps nobody
    dedupe_connected(card)
    # NOFOLLOW writes: a link at any directory on the path refuses; a link at the page is replaced.
    # The entity lands in THIS workspace, never through a link into another's tree. A refused page
    # (a KG directory that is a planted link, not a plain folder) is a clean EntityRefused, not a
    # 500; a refused back-link is skipped so one hostile neighbour never fails the whole upsert.
    try:
        _wp.write_text_inside(root, rel, render_card(card, kind, fm))
    except _wp.PathRefused as exc:
        raise EntityRefused(f"{rel} is not a plain path in this workspace — {exc}") from exc
    back_links = []
    for back_rel, back_text in back_plans:
        try:
            _wp.write_text_inside(root, back_rel, back_text)
        except _wp.PathRefused:
            continue
        back_links.append(back_rel)
    return {"path": rel, "created": not existed, "changed": True, "facts_written": written,
            "already_recorded": max(0, len(facts) - sum(filed.values())),
            "links_resolved": resolved, "links_missing": unresolved,
            "links_docs": documents,
            "links_rewritten": rewritten_all, "kind": kind, "name": name, "date": day,
            "dates": new_stamps, "back_links": back_links, "migrated": bool(migrated),
            "filed": filed, "sections": list(shape or CARD_SECTIONS.get(kind, ())),
            # WHICH template shaped a NEW card: the organisation's own file, named by its path. It
            # used to read `"template": "company"` — meaning the company's (organisation's) template,
            # read by agents as "built from the company KIND" on a person page (Vexa-ai/vexa#1783).
            **({"template": f"_global/kg/templates/{kind}.md"} if shape else {})}


# ── candidate names, mechanically (the phase's pre-pass) ─────────────────────────────────────────
#
# THE POINT OF THIS BEING CODE. The write-back phase used to spend a whole model call finding out
# that it had nothing to do — measured at 118-136s on Haiku against a 31-47s answer, which keeps the
# worker busy 3x longer and queues every message the person sends behind it. Extracting the names is
# a regex and a directory listing; only writing the FACTS needs a model. So the cheap half runs
# first, in code, and a turn whose names all already have pages never reaches a model at all.
#
# It is also the SSOT for the measure: `core/flows/eval/dna/score.py` imports this function rather
# than keeping a second regex. Two spellings of "what counts as a name" is how a scorer ends up
# measuring something the product never looked for.

# A capitalised RUN of two or more words — "Brightwater Picture Studios", "Robin Vale". Single
# capitalised words are deliberately not counted: at the start of a sentence every word is one, and
# a rule that fires on "The" and "Monday" is about English, not about the knowledge graph.
#
# `and` and `the` are NOT intra-name particles, and the first version had them: it read "Fernhill Loyalty
# Card and Northwind Labs" as ONE name, undercounting by exactly the amount a note listing several dead
# names does.
#
# THE CONNECTOR IS `[ \t]+`, NOT `\s+` (F202/F203/F204/F205). `\s` matches a newline, so the old
# pattern joined the last capitalised word of one line to the first of the next into a single
# "name" — two lines of an unrelated list, or a heading and the sentence under it, read as one
# entity. A name is a phrase someone said in a row; it does not survive a line break.
#
# THE LETTERS ARE UNICODE (2026-10-13). The first spelling was `[A-Z][a-zA-Z'’\-]+`, so a name stopped
# at its first non-ASCII letter: "Jardim-Escola João de Deus de Belas" came out as "Jardim-Escola Jo"
# and "Deus de Belas", and the write-back phase asked for a page for each half. A word is now any run
# of letters (digits, apostrophes and hyphens inside it), and it opens a name when its first letter
# is upper case in any script. `re` has no `\p{Lu}`, so the test is `str.isupper()` on the token.
_WORD = re.compile(r"[^\W\d_][\w'’\-]*")
_BLANK = re.compile(r"[ \t]+")
_PARTICLES = frozenset({"of", "de", "del", "van", "von", "da", "di"})


def _capitalised(word: str) -> bool:
    return len(word) >= 2 and word[0].isupper()


def _name_runs(body: str):
    """Every capitalised RUN of two or more words in ``body``, as the text it spans.

    The connector is spaces or tabs only (never a newline — F202-F205 below), and a lower-case
    particle joins two capitalised words when it sits between them ("João de Deus")."""
    toks = []
    for m in _WORD.finditer(body):
        w = m.group(0).rstrip("'’-")
        if w:
            toks.append((m.start(), m.start() + len(w), w))

    def joined(a: int, b: int) -> bool:
        return bool(_BLANK.fullmatch(body[toks[a][1]:toks[b][0]]))

    i = 0
    while i < len(toks):
        if not _capitalised(toks[i][2]):
            i += 1
            continue
        last, caps, j = i, 1, i + 1
        while j < len(toks) and joined(last, j):
            if _capitalised(toks[j][2]):
                last, caps, j = j, caps + 1, j + 1
                continue
            if (toks[j][2] in _PARTICLES and j + 1 < len(toks) and joined(j, j + 1)
                    and _capitalised(toks[j + 1][2])):
                last, caps, j = j + 1, caps + 1, j + 2
                continue
            break
        if caps >= 2:
            yield body[toks[i][0]:toks[last][1]]
        i = last + 1 if last > i else i + 1
_FENCE = re.compile(r"```[\s\S]*?```")
_HEADING = re.compile(r"^#{1,6}\s.*$", re.M)
_MD_LINK = re.compile(r"\[[^\]]+\]\([^)]*\)")
# A QUOTED SPAN IS SOMEBODY ELSE'S TITLE, NOT A NAME THE TURN IS INTRODUCING (F205). "This Week At
# FINOS: Week Of August 17, 2026" is a web page's own headline, repeated verbatim inside the
# model's prose because that is what search returned — the turn is reporting a title, not meeting
# an entity called "Week Of August". Masked the same way a fenced block or a heading is: it is
# text ABOUT the turn's content, not content the turn is asserting. Both quote styles the product's
# own text mixes (curly from prose, straight from anything pasted or copied).
_QUOTED = re.compile(r"[\"“][^\"”]{1,200}[\"”]")
_POSSESSIVE = re.compile(r"[’']s$")
_NOT_A_NAME = {"Open Items", "Action Items", "Next Steps", "Open Questions", "Decided Committed"}

# ⚠ MEASURED FALSE POSITIVE. Over ten real DNA notes the extractor flagged "Complete SSO",
# "Ask ASF", "Co-author TAC", "Lead TAC", "Attend SIGGRAPH", "Escalate GitHub", "Await PR" — every
# one a Committed-section bullet, which by convention opens with an imperative verb and is followed
# by an acronym. Those are not names anybody failed to write; counting them inflated the deficit by
# roughly a third and would have sent the phase off to create pages for them.
#
# "then" / "say" ADDED (F202/F203). `behavior/asks/create.md` and `extend.md` — the skill text a
# `create`/`extend` turn runs as its own prompt, machinery no less than a Committed bullet — read
# "Then WRITE IT, at that exact path." and "Say ONE line naming what you made", and neither leading
# word was in this set: "WRITE IT" and "ONE" both capitalise every letter for emphasis in ordinary
# instruction prose, which is exactly what `_BARE_NAME` cannot distinguish from a name. Measured on
# a live `/extend` turn (ledger, 2026-09-03): the write-back phase asked to create pages for "Then
# WRITE IT" and "Say ONE" — no person, company, meeting, project or decision by either name.
_LEADING_VERB = {
    "add", "address", "agree", "answer", "ask", "assign", "attend", "await", "book", "bring",
    "build", "can", "check", "circulate", "clarify", "close", "co-author", "complete", "confirm",
    "consider", "continue", "create", "decide", "define", "deliver", "deploy", "did", "discuss",
    "do", "does", "draft", "escalate", "explore", "file", "finalize", "finalise", "find", "fix",
    "follow", "get", "give", "has", "have", "identify", "if", "include", "incorporate",
    "investigate", "invite", "is", "keep", "land", "lead", "let", "look", "make", "merge", "move",
    "open", "organise", "organize", "pick", "plan", "post", "prepare", "present", "propose",
    "provide", "publish", "raise", "reach", "read", "record", "report", "request", "require",
    "resolve", "review", "revisit", "run", "say", "schedule", "send", "set", "share", "should",
    "start", "submit", "support", "take", "test", "that", "the", "then", "these", "this",
    "those", "track", "update", "using", "verify", "wait", "was", "were", "what", "when", "where",
    "which", "who", "why", "will", "work", "would", "write", "your",
}

# ⚠ MEASURED 2026-09-06, fr_e37676879d4c1ec7 (Vexa-ai/vexa#1620). The write-back phase after a turn
# that wrote `policy/visibility.md` — three multiple-choice options — asked for a page called
# "Any Vexa": the head of the option line *"Any Vexa meeting on the org"*. An option is a PHRASE,
# and "Any" is capitalised because the line starts there, not because it names anything. The part
# that IS a name, "Vexa", already had pages.
#
# Determiners and quantifiers only, and only ones that never open a name: "New" (New York Times),
# "First" and "Last" (First Republic Bank) and "One" (One Medical) all do, so none of them is here.
_LEADING_DETERMINER = {
    "all", "another", "any", "both", "each", "either", "every", "few", "many", "most", "much",
    "neither", "none", "several", "some", "such",
}

# The one set the extractor tests — a first word that cannot start a name, whichever way it fails.
_LEADING_NOT_A_NAME = _LEADING_VERB | _LEADING_DETERMINER


# SPEECH NOISE AT THE HEAD OF A NAME — the one list, owned here, read by both consumers that see a
# transcript: the chip extractor (`core/agent/shared/terms.py`) and the write-back pre-pass
# (`missing_names` below). Measured on the DNA TSC transcript of 2026-03-02: eight of 28 candidates
# were "But I'll", "So Cameron", "That's John", "And Gabe"… — a sentence opens with a capitalised
# function word and the next word is capitalised too. Measured again on app.dev, 2026-10-11: the
# write-back phase read "So Vexam, which is the Finos project" and wrote a project page called
# "So Vexam" — an ASR spelling of Vexa behind a discourse opener.
#
# Stripped by the CONSUMERS, not inside `candidate_names`: that function is the decision-24.4
# metric `core/flows/eval/dna/score.py` imports, tuned on written notes, and a corpus correction
# applied inside it would move a number nobody was watching.
#
# THE TRADE, STATED: "On Semiconductor" and "Our World in Data" lose their first word and then fall
# to the two-word floor. One page or chip missed, against a junk page per meeting.
LEADING_SPEECH_NOISE = frozenset({
    # sentence openers
    "so", "but", "and", "also", "then", "now", "well", "actually", "just", "right", "okay", "ok",
    "yeah", "yes", "no", "oh", "plus", "or", "if", "when", "while", "because", "though", "although",
    "like", "maybe", "anyway", "basically", "honestly", "obviously",
    # demonstratives and possessives that read as part of a name
    "that", "that's", "this", "these", "those", "the", "a", "an",
    "our", "your", "their", "his", "her", "its", "my",
    # pronouns and their contractions — "But I'll" survives the opener strip as "I'll"
    "i", "i'll", "i'm", "i've", "i'd", "we", "we'll", "we're", "we've", "they", "they'll",
    "they're", "they've", "he", "he's", "she", "she's", "it", "it's", "you", "you'll", "you're",
    "you've",
    # prepositions that open a clause
    "on", "in", "at", "for", "to", "with", "from", "by", "as", "of", "about", "into", "over",
})


def strip_leading_noise(name: str) -> str:
    """Drop leading speech-noise words until the first real one, then hold the two-word floor.

    Repeated rather than single-pass: "And so Cameron" is one utterance and two noise words. What is
    left has to still be a NAME — one word is not, by the extractor's own rule — so a candidate that
    shrinks to a single word ("So Vexam" → "Vexam") is dropped entirely rather than admitted through
    a back door the two-word floor was closed against. Returns "" for a dropped candidate."""
    parts = name.split()
    while parts and parts[0].lower().replace("’", "'") in LEADING_SPEECH_NOISE:
        parts = parts[1:]
    return " ".join(parts) if len(parts) >= 2 else ""


def candidate_names(text: str, *, mask_linked: bool = True) -> list[str]:
    """Proper names in a piece of prose, in order of appearance, de-duplicated.

    A PROXY, and it says so: it cannot know that "Technical Steering Committee" deserves a page. It
    is a good proxy because it is exactly the shape decision 24 names — a name went past and nothing
    was created — and because the only way to improve the number is to write the page.

    ``mask_linked`` drops names that are already a ``[[wikilink]]`` or a markdown link. TRUE for the
    measure (a linked name is not a failure). FALSE for the phase's pre-pass, because a ``[[Name]]``
    whose page does not exist renders as an inert "not found" chip — the index, not the brackets,
    decides whether a page is there. A link to a DOCUMENT is masked in either mode: it is a
    reference, not a name (``is_document_ref``)."""
    if not text:
        return []
    fm = _FRONTMATTER.match(text)
    body = text[fm.end():] if fm else text
    body = _FENCE.sub(" ", body)
    body = _HEADING.sub(" ", body)
    # QUOTED SPANS ARE MASKED UNCONDITIONALLY (F205), not gated on `mask_linked` — a quoted title is
    # not a name either extraction mode should see: it is somebody else's headline sitting inside the
    # turn's own prose, not a `[[wikilink]]` and not an entity this turn is introducing.
    body = _QUOTED.sub(" ", body)
    if mask_linked:
        body = _WIKILINK.sub(" ", body)
        body = _MD_LINK.sub(" ", body)
    else:
        # A DOCUMENT LINK IS MASKED HERE TOO (Vexa-ai/vexa#1620). Unwrapping `[[structure]]` drops a
        # FILENAME into the text as though somebody had said a name; only a target spelled the way a
        # name is spelled is unwrapped for the pre-pass to read.
        body = _WIKILINK.sub(lambda m: " " if is_document_ref(m.group(1)) else " " + m.group(1) + " ",
                             body)
    out: list[str] = []
    for run in _name_runs(body):
        n = _POSSESSIVE.sub("", " ".join(run.split())).strip()
        if not n or n in _NOT_A_NAME or n in out:
            continue
        if n.split()[0].lower() in _LEADING_NOT_A_NAME:
            continue
        out.append(n)
    return out


def known_slugs(root) -> set:
    """Every entity slug this workspace already holds — read from `kg/entities/`, never from the
    generated index, because the index can be one write behind and a stale index means a duplicate
    page."""
    out = set()
    for kind in KINDS:
        out |= {name[:-3] for name, _text in _kind_entries(root, kind)}
    return out


def known_names(root) -> set:
    """Every key a page in this workspace already answers to: the entity slugs ``known_slugs`` reads
    off the filenames, plus the slug of each page's ``title`` and of each of its ``aliases``, plus
    the document pages.

    A FILENAME IS ONE SPELLING OF A PAGE, NOT THE ONLY ONE. A page whose title was changed, or one
    carrying an alias, is a page this desk holds under a name its filename does not say — and the
    question being asked is whether the desk already answers to a name, not whether one file is
    called it. Reading the pages costs one small read each, on the same tree ``index_rows`` already
    walks; the alternative costs a duplicate page nobody merges."""
    out = set(known_slugs(root))
    for kind in KINDS:
        for _name, text in _kind_entries(root, kind):
            fm, _body = split_frontmatter(text)
            for value in [_fm_get(fm, "title")] + _list_field(_fm_get(fm, "aliases")):
                if value:
                    out.add(slugify(value))
    out |= workspace_docs(root)
    out.discard("")
    return out


def _tokens(slug: str) -> list:
    return [t for t in str(slug or "").split("-") if t]


def _contains_aligned(big: str, small: str) -> bool:
    """Is ``small`` inside ``big``, meeting one of its edges at a token boundary?

    "bank-governing-board" sits inside "examplebank-governing-board": the dropped "Example" cuts the first token
    mid-word, so a token test cannot see it and a prefix test cannot either — but the two slugs END
    together. Requiring ONE aligned edge is what separates that from "ana-lee" inside "diana-leeds",
    where the overlap meets no boundary at either end and the two names are simply different
    people."""
    i = big.find(small)
    while i != -1:
        if i == 0 or big[i - 1] == "-" or i + len(small) == len(big) or big[i + len(small)] == "-":
            return True
        i = big.find(small, i + 1)
    return False


def _shadows(slug: str, known: str) -> bool:
    """Does a page keyed ``known`` already cover the name whose slug is ``slug``?

    ⚠ MEASURED 2026-09-06, fr_e805ab2ab6675bff (Vexa-ai/vexa#1620): the phase offered
    "Bank Governing Board" while `kg/entities/project/examplebank-governing-board.md` sat on the desk. The
    "Example" was dropped somewhere upstream, and every test this function had — exact slug, then a
    prefix — compares from the LEFT, which is precisely the end that was damaged.

    Three ways, in the order they cost anything: the same slug; one slug contained in the other with
    an aligned edge — a truncation ("zenith-si" in "zenith-sig", F204) or a dropped prefix
    ("bank-governing-board" in "examplebank-governing-board"); and one slug's TOKENS a subset of the other's,
    which catches the same near-duplicate when the words are reordered.

    BOTH CONTAINMENT TESTS NEED TWO TOKENS ON THE CONTAINED SIDE. Without that floor a one-word page
    — "Board" — would shadow every name ending in it. The trade this makes is the one
    ``_drop_prefixes`` already states: a page not written this turn, written the next time the name
    appears on its own, against a permanent near-duplicate that nothing merges and nobody links."""
    if not slug or not known:
        return False
    if slug == known:
        return True
    a, b = _tokens(slug), _tokens(known)
    if len(a) >= 2 and _contains_aligned(known, slug):
        return True
    if len(b) >= 2 and _contains_aligned(slug, known):
        return True
    if len(a) >= 2 and set(a) <= set(b):
        return True
    if len(b) >= 2 and set(b) <= set(a):
        return True
    return _near_variant(slug, known)


def _edit_distance(a: str, b: str, cap: int) -> int:
    """Levenshtein distance, stopping early once every path is past ``cap`` (returns ``cap + 1``)."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > cap:
            return cap + 1
        prev = cur
    return prev[-1]


def _near_variant(slug: str, known: str) -> bool:
    """Is ``slug`` a mis-hearing or mis-spelling of the page keyed ``known``?

    ⚠ MEASURED 2026-10-11 on app.dev: speech recognition wrote "Vexa" as "Vexam", and the write-back
    phase made a page for the variant beside the page for the real thing. Every other test in
    ``_shadows`` is about truncation and word order; none sees one letter wrong.

    One edit when the longer slug has five characters or more and the shorter has four ("vexam" →
    "vexa"); two edits once both have twelve ("robin-valentine" / "robyn-valentyne"). Below that
    floor two short names a letter apart are usually two different things ("Ada" / "Ida").

    THE TRADE, STATED: "James Holl" and "James Hall" are one edit apart and can be two people. The
    cost is one page not written this turn — it is written the next time the name arrives with a
    source of its own, under the alias the person adds — against a duplicate page per ASR variant,
    which nothing merges. Known variants the desk has already seen belong in a page's ``aliases``;
    ``known_names`` reads those, so a recorded variant is an exact match, not a guess."""
    short, long_ = sorted((slug, known), key=len)
    if len(long_) < 5 or len(short) < 4:
        return False
    cap = 2 if len(short) >= 12 else 1
    return _edit_distance(slug, known, cap) <= cap


# ── WHAT THE WRITE-BACK PRE-PASS DOES NOT READ, AND WHAT IT NEVER PROPOSES (2026-10-13) ─────────────
#
# Measured on app.dev, fourteen friction reports in one day, every one the agent declining a page the
# phase asked for: a routine's format placeholder ("YYYY-MM-DD HH"), an instruction's emphasis ("TWO
# LINES"), button and field labels written in bold ("Reset Token", "Client Secret", "Message
# Content"), a token example ("Bot MTI…"), box labels from a diagram ("OT CONTAINER"), a sentence
# start ("Next I'm"), an HTTP reason phrase ("Service Unavailable") and components ("Realtime API",
# "Second Chromium"). A page is for a person, company, meeting, project or decision; none of these is
# one, and a proposal the agent has to decline costs a model round trip and a friction report.
#
# FOR THE PHASE ONLY. `candidate_names` stays the decision-24.4 metric (`core/flows/eval/dna/score.py`)
# and the chip extractor's proxy; these rules are about what the phase may ASK FOR, and they prefer a
# missed page — written the next time the name arrives on its own — to a junk proposal every turn.

_BOX_DRAWING = re.compile(r"[\u2500-\u259F]")
_TABLE_OR_BOX_ROW = re.compile(r"^\s*[|+].*[|+]\s*$")
_INLINE_CODE = re.compile(r"(`+)[^`\n]*?\1")
_STRONG = re.compile(r"(\*\*|__)(?=\S)([^\n]+?)(?<=\S)\1")

#: Words that make a run a placeholder rather than a name: date/time format letters.
_FORMAT_WORD = re.compile(r"^[YMDHhmsST:/.\-]*(?:YY|MM|DD|HH|hh|mm|ss)[YMDHhmsST:/.\-]*$")

#: A person never names themself mid-name: "Next I'm", "Nothing I'm", "And I'd".
_PRONOUN_WORDS = frozenset({
    "i", "i'm", "i'll", "i've", "i'd", "we", "we're", "we'll", "we've", "we'd", "you", "you're",
    "you'll", "you've", "you'd", "they", "they're", "they'll", "they've", "they'd", "he's", "he'll",
    "he'd", "she's", "she'll", "she'd", "it's", "it'll", "let's", "that's", "there's", "here's",
})

#: The last word of a UI label, a product component or an interface part, not of an organisation.
_COMPONENT_TAIL = frozenset({
    "api", "apis", "id", "ids", "token", "tokens", "secret", "secrets", "key", "keys", "portal",
    "generator", "content", "history", "channel", "channels", "button", "buttons", "tab", "tabs",
    "panel", "settings", "setting", "menu", "field", "fields", "url", "urls", "uri", "sdk", "cli",
    "endpoint", "endpoints", "container", "browser", "intent", "intents", "scope", "scopes",
    "permission", "permissions", "dialog", "modal", "toggle", "option", "options", "label",
    "application", "applications", "webhook", "webhooks", "server", "adapter", "adaptor",
})

#: The first word of an instruction to press something, or an ordinal before a component.
_UI_LEAD = frozenset({
    "click", "press", "tap", "select", "enable", "disable", "grant", "copy", "paste", "toggle",
    "tick", "choose", "reset", "view", "second", "third", "fourth", "fifth",
})


def _http_phrases() -> frozenset:
    from http import HTTPStatus
    return frozenset(s.phrase.lower() for s in HTTPStatus)


_HTTP_PHRASES = _http_phrases()


def mask_for_writeback(text: str) -> str:
    """The text with everything that is not prose about the world blanked out: fenced blocks
    (closed or not — a streamed reply can end inside one), diagram and table rows, inline code and
    bold labels. Line count is kept, so nothing on two sides of a blank joins into one name."""
    out: list[str] = []
    fence = ""
    for line in (text or "").split("\n"):
        m = _FENCE_OPEN.match(line)
        if m:
            tok = m.group(1)
            if not fence:
                fence = tok
            elif tok[0] == fence[0] and len(tok) >= len(fence):
                fence = ""
            out.append("")
            continue
        if fence or _BOX_DRAWING.search(line) or _TABLE_OR_BOX_ROW.match(line):
            out.append("")
            continue
        out.append(line)
    body = "\n".join(out)
    body = _INLINE_CODE.sub(" ", body)
    return _STRONG.sub(" ", body)


def is_proposable_name(name: str) -> bool:
    """Could ``name`` be a person, company, meeting, project or decision? A lexical floor, not a
    classifier: it rejects only the shapes measured above, and the phase's prompt carries the rest."""
    words = name.split()
    if len(words) < 2:
        return False
    low = [w.lower().replace("’", "'") for w in words]
    if name.lower() in _HTTP_PHRASES:
        return False
    if any(w in _PRONOUN_WORDS for w in low):
        return False
    if low[0] in _UI_LEAD or low[-1] in _COMPONENT_TAIL:
        return False
    if any(_FORMAT_WORD.match(w) for w in words):
        return False
    # SHOUTING, not an acronym: no lower-case letter anywhere and a word of four or more capitals
    # ("TWO LINES", "OT CONTAINER"). "DNA TSC" — short acronyms only — still passes.
    if not any(ch.islower() for ch in name) and any(len(w) >= 4 for w in words):
        return False
    # A token, a hash or an id: a word with a digit in it, eight characters or longer.
    if any(len(w) >= 8 and any(ch.isdigit() for ch in w) for w in words):
        return False
    return True


def missing_names(roots, texts, *, limit: int = 8) -> list[str]:
    """The names these texts touched that no mounted desk has a page for, in order, capped.

    This is the whole pre-pass: empty means the phase has nothing to do and no model call is made.
    The cap is here rather than in the prompt because the list IS the budget — a phase handed forty
    names either ignores the cap or runs for four minutes. Eight matches the phase's tool-call cap:
    a list longer than the budget can finish is a plan that gets cut off every single time, and the
    names at the end of it are never the ones anybody chose to drop.

    NEVER A NAME THE DESK ALREADY ANSWERS TO. The subtraction is ``_shadows`` against
    ``known_names`` — slugs, titles, aliases and document pages, near-duplicates included — because
    a proposal is a page about to be written, and the page it duplicates is the one nobody finds
    afterwards."""
    known: set = set()
    for r in roots:
        try:
            known |= known_names(r)
        except OSError:
            continue
    seen: list[str] = []
    for t in texts:
        for raw in candidate_names(mask_for_writeback(t), mask_linked=False):
            # A TRANSCRIPT OPENS SENTENCES WITH "So", "And", "Well"… (``LEADING_SPEECH_NOISE``):
            # "So Vexam" is the opener and an ASR spelling of Vexa, not a project. The same strip
            # the chip extractor applies, from the same list.
            n = strip_leading_noise(raw)
            if not n or not is_proposable_name(n):
                continue
            slug = slugify(n)
            if not slug or n in seen:
                continue
            if any(_shadows(slug, k) for k in known):
                continue
            seen.append(n)
    return _drop_prefixes(seen)[:limit]


def _drop_prefixes(names: list[str]) -> list[str]:
    """Drop a name that is a PREFIX of another one in the same list — the longer spelling wins.

    "James Holl" beside "James Hollister" is one person and one page, and truncation only ever
    produces the shorter. Deliberately a plain prefix rather than a word-boundary one: the cut that
    matters here lands MID-WORD ("James Hollis"), which a word-boundary test does not see.

    The trade, stated: "John Smith" in a turn that also names "John Smithson" is dropped, and no
    lexical rule can tell those two cases apart. That costs one page not written this turn — it is
    written the next time the name appears on its own — against a permanent `james-hollis.md` that
    nothing will ever link to or clean up. Order is preserved, so the first mention still leads."""
    out = []
    for n in names:
        if any(other != n and other.startswith(n) for other in names):
            continue
        out.append(n)
    return out


# ── the index that rides in every dispatch ───────────────────────────────────────────────────────

def _last_updated(text: str, fallback: str) -> str:
    days = _DATED_HEADING.findall(text or "")
    if days:
        return max(days)
    fm, _ = split_frontmatter(text or "")
    return _fm_get(fm, "created") or fallback


def index_rows(root) -> list[tuple[str, str, str, str]]:
    root = Path(root)
    rows: list[tuple[str, str, str, str]] = []
    for kind in KINDS:
        for fname, text, mtime_s in entity_pages(root, kind):
            fm, _ = split_frontmatter(text)
            # `kg/templates/` is not the only place a shape can hide: a doc whose frontmatter says
            # `template: true` is a SHAPE wherever it sits, and the kg-links rule already forbids
            # citing one. Listing it here would put it back in front of the model on every turn.
            if (_fm_get(fm, "template") or "").lower() == "true":
                continue
            title = _fm_get(fm, "title") or fname[:-3]
            try:
                mtime = _dt.date.fromtimestamp(mtime_s).isoformat() if mtime_s else ""
            except (OSError, ValueError, OverflowError):
                mtime = ""
            rows.append((kind, title, f"{ENTITIES_DIR}/{kind}/{fname}", _last_updated(text, mtime)))
    # A PAGE OUTSIDE ITS KIND'S FOLDER IS STILL A PAGE (a real workspace, 2026-10-14: a company page
    # written at `kg/entities/<name>.md` was missing from the index). Listed where it is, under the
    # kind its frontmatter states, or `unfiled`.
    for fname in _wp.list_files_inside(root, ENTITIES_DIR, suffix=".md"):
        if fname.lower() == "index.md":
            continue
        rel = f"{ENTITIES_DIR}/{fname}"
        data = _wp.read_bytes_inside(root, rel)
        if data is None:
            continue
        text = data.decode("utf-8", errors="replace")
        fm, _ = split_frontmatter(text)
        if (_fm_get(fm, "template") or "").lower() == "true":
            continue
        kind = (_fm_get(fm, "type") or "").strip().lower()
        st = _wp.stat_inside(root, rel)
        try:
            mtime = _dt.date.fromtimestamp(st.st_mtime).isoformat() if st else ""
        except (OSError, ValueError, OverflowError):
            mtime = ""
        rows.append((kind if kind in KINDS else "unfiled", _fm_get(fm, "title") or fname[:-3], rel,
                     _last_updated(text, mtime)))
    return rows


def file_strays(root) -> "list[tuple[str, str]]":
    """Move each page at `kg/entities/<name>.md` whose frontmatter names a kind into that kind's
    folder, when nothing is there yet. Returns ``[(old, new)]`` — the caller commits both."""
    moved = []
    root = Path(root)
    for fname in _wp.list_files_inside(root, ENTITIES_DIR, suffix=".md"):
        if fname.lower() == "index.md":
            continue
        old = f"{ENTITIES_DIR}/{fname}"
        data = _wp.read_bytes_inside(root, old)
        if data is None:
            continue
        fm, _ = split_frontmatter(data.decode("utf-8", errors="replace"))
        kind = (_fm_get(fm, "type") or "").strip().lower()
        if kind not in KINDS:
            continue
        new = f"{ENTITIES_DIR}/{kind}/{fname}"
        if _wp.is_file_inside(root, new):
            continue
        try:
            _wp.write_bytes_inside(root, new, data)
            _wp.unlink_inside(root, old)
        except (_wp.PathRefused, OSError):
            continue
        moved.append((old, new))
    return moved


def render_index(root, slug: str = "") -> str:
    rows = index_rows(root)
    head = f"# Entities in {slug}" if slug else "# Entities"
    if not rows:
        return (head + "\n\nNo entity pages exist here yet. The first name this turn learns something"
                " about gets one — `entity_upsert` creates it in a single call.\n")
    shown, omitted = rows[:INDEX_MAX_ROWS], max(0, len(rows) - INDEX_MAX_ROWS)
    body = [head, "", f"{len(rows)} pages. Regenerated on every `entity_upsert` — never edit by hand.",
            "", "| kind | name | path | last updated |", "|---|---|---|---|"]
    body += [f"| {k} | {t} | `{p}` | {u} |" for k, t, p, u in shown]
    if omitted:
        body.append(f"\n_{omitted} more not listed — read `{ENTITIES_DIR}/` directly for the rest._")
    return "\n".join(body) + "\n"


def write_index(root, slug: str = "") -> str:
    # NOFOLLOW: a link planted at `kg` or `kg/INDEX.md` is replaced, never written through.
    _wp.write_text_inside(root, INDEX_PATH, render_index(root, slug))
    return INDEX_PATH


# ── the commit ───────────────────────────────────────────────────────────────────────────────────

def commit_entity(root, paths, *, subject_path: str, created: bool,
                  author=None, trailers=()):
    """ONE commit, BY PATHSPEC, carrying the F31 subject shape ``<workspace>: <path> — added|updated``.

    By pathspec on purpose, and for a standing reason rather than a local nicety: ``git commit``
    commits THE INDEX, so a bare ``add`` + ``commit`` here would sweep in whatever a concurrently
    running worker turn had staged in the same repo and file it under this message. The index is a
    write surface with no owner; naming the paths is how this writer stays in its own lane. The
    subject names the ENTITY page even when `kg/INDEX.md` rides along, because that is the change a
    reader of ``git log --oneline`` came for. ``trailers`` (``"Key: value"`` lines) close the
    message: who wrote the change when it was not the person (an agent acting for them)."""
    root = Path(root)
    if not (root / ".git").is_dir():
        return None
    env = {"GIT_COMMITTER_NAME": "Vexa", "GIT_COMMITTER_EMAIL": "platform@vexa.ai"}
    if author:
        env["GIT_AUTHOR_NAME"], env["GIT_AUTHOR_EMAIL"] = author

    def git(*args):
        # workspaces.shared.gitexec: nothing the workspace's repository configures runs here
        return run_git(root, *args, env=env)

    paths = [str(p) for p in paths if p]
    if not paths:
        return None
    git("add", "--", *paths)
    if not git("diff", "--cached", "--name-only", "--", *paths).stdout.strip():
        return None
    subject = f"{root.name}: {subject_path} — {'added' if created else 'updated'}"[:72]
    if trailers:
        subject += "\n\n" + "\n".join(trailers)
    if git("commit", "-m", subject, "--", *paths).returncode != 0:
        return None
    return git("rev-parse", "HEAD").stdout.strip() or None
