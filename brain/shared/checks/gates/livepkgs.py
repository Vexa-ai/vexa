"""shared/checks/gates/livepkgs.py · the live packages (<PKG_PACKAGES>/<n>_<name>/), compiled once by pkg/, for the core's gates.

The gates that judge package data (shared/checks/gates/seal's derived words, shared/checks/gates/coremin's denylist, shared/checks/gates/contractgoldens'
splits, tool steps and link names) read what the live packages compile to, never the dev stand's seed tree, which nothing
installs ("those gates check the old tree, not the live one"). The packages are the folder the caller
names in PKG_PACKAGES (an absolute path; nothing in this tree names where they live). One compile of every package takes ~20 s,
so its result is kept in results/live-compiled.json, keyed by the folder and by the size and mtime of every file under it and
under pkg/; any change there compiles again.

compiled(root) -> (files, failures): files [(label, body)] with label "packages/<package>:<compiled path>" for every JSON
object the compile writes (seed files excluded); failures [(package, why)] for a package that does not compile on its own, which a
gate prints as a finding and does not count. With PKG_PACKAGES unset or not a folder, or no installer/pkg/ (the image): ([], [])."""
import hashlib, json, os, sys


def packages_dir():
    """the live packages' folder, from PKG_PACKAGES (as pkg.corepath.packages_root reads it), or None when unset or missing"""
    p = os.environ.get("PKG_PACKAGES")
    return os.path.abspath(p) if p and os.path.isdir(p) else None


def _key(root, pk):
    h = hashlib.sha256()
    h.update(("%s\n" % pk).encode())
    for top in (pk, os.path.join(root, "installer", "pkg")):
        for d, dirs, fs in os.walk(top):
            dirs[:] = sorted(x for x in dirs if x not in ("__pycache__", "node_modules", ".git"))
            for f in sorted(fs):
                if f.endswith(".pyc"): continue
                st = os.stat(os.path.join(d, f))
                h.update(("%s/%s %d %d\n" % (os.path.relpath(d, root), f, st.st_size, st.st_mtime_ns)).encode())
    return h.hexdigest()


def compiled(root):
    pk = packages_dir()
    if pk is None or not os.path.isdir(os.path.join(root, "installer", "pkg")):
        return [], []
    cache, key = os.path.join(root, "results", "live-compiled.json"), _key(root, pk)
    try:
        c = json.load(open(cache, encoding="utf-8"))
        if c.get("key") == key: return [tuple(x) for x in c["files"]], [tuple(x) for x in c["failures"]]
    except (OSError, ValueError, KeyError):
        pass
    sys.path.insert(0, os.path.join(os.path.abspath(root), "installer")); sys.dont_write_bytecode = True
    from pkg.disk import from_disk
    from pkg.compiler import compile_package
    D = from_disk(pk)
    files, failures = [], []
    for name in sorted(D.names()):
        try: out = compile_package(D, name)
        except Exception as e:  # noqa: BLE001 · a package that does not compile alone is a finding, not a gate's failure
            failures.append((name, str(e)[:200])); continue
        for path, text in sorted(out.items()):
            if not path.endswith(".json") or path.endswith(".seed.json"): continue
            try: body = json.loads(text)
            except ValueError: continue
            if isinstance(body, dict): files.append(("packages/%s:%s" % (name, path), body))
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    json.dump({"key": key, "files": files, "failures": failures}, open(cache, "w", encoding="utf-8"))
    return files, failures


def of_kind(root, kind):
    """[(label, body)] of the compiled objects of one kind"""
    return [(p, x) for p, x in compiled(root)[0] if x.get("kind") == kind]
