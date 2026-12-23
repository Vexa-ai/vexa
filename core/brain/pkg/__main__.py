"""python3 -m pkg · compile on this machine, install into a brain over its /mcp endpoint.

    python3 -m pkg build   <packages folder>... <name>
        compile one package from disk and print its release manifest. No brain.
    python3 -m pkg signin  --brain <origin>
        once per brain: the browser opens on the brain's sign-in. The refresh token is kept in ~/.config/pkg (0600), with the
        origin, so the tools below (and every other pkg tool) reach that brain with no --brain when it is the only sign-in.
    --brain is optional everywhere: without it the brain is $VEXA_BRAIN, else the one signed in to (wire.brain_origin).
        There is no built-in default.
    python3 -m pkg whoami  --brain <origin>
    python3 -m pkg install [--brain <origin>] [<packages folder>...] <name>... | changed  [--bump] [--watch] [--all] ...
        THE install path, hot, from this working tree (pkg/hot.py says it all): the lock, the order, the version, the saved
        patch, the real-data stop, one batch and its read-back, the tests beside, one JSON line per package.
    python3 -m pkg uninstall --brain <origin> <name> [--dry-run]
        end the package's landed Setup and its Installed record in ONE batch (only installed packages show, so its
        sidebar entries go with it). Ending can be undone; its records stay as substrate; installing it again un-ends
        installed:<name>, and versions still only move forward.

The one loop, in install(): read what the plan needs (live, through wire.LiveBrain), write, read again, check.
"""
import datetime
import json
import os
import re
import subprocess
import sys
import time

from . import wire
from .compiler import compile_package
from .disk import folders, from_disk
from .contributions import end as end_contributions
from .install import LANDING, RETIRED, plan, retired_read_back, waits_for
from .load import Refused


def uninstall(client, name, dry_run=False):
    """End installed:<name>, the Setup of its version (setup:<name>/<version>) and the Contributions that release wrote (its
    release record's `contributions`: the columns and sections it added to other packages' lists and pages) as one batch, the
    install op first (the core lets only an install batch touch what is landed on "all"), and the member links its identity holds in
    the package's own Groups (its release's `members`) and "all"'s see on its public seeded records (its release's `public`)
    taken away. Nothing else is touched: a person's pins and records stay."""
    B = wire.LiveBrain(client)
    installed = B.read("installed:" + name)
    if installed is None or (B.get(installed["id"]) or {}).get("ended"):
        return {"package": name, "uninstalled": False, "why": "not installed"}
    version = json.loads(installed["body"])["version"]
    ops = [{"op": "install"}]
    setup = B.read("setup:%s/%s" % (name, version))
    if setup and not (B.get(setup["id"]) or {}).get("ended"):
        ops.append({"op": "end", "id": setup["id"], "reason": "uninstalled"})
    release = json.loads(installed["body"]).get("release") or "%s@%s" % (name, version)
    found = B.read("release:" + release)
    declared = (json.loads(found["body"]).get("contributions") or []) if found else []
    ops += end_contributions(B, declared, "uninstall of " + release, "uninstall:" + release, {}, package=json.loads(installed["body"]).get("package"))
    from .install import dropped_members                   # its identity leaves the Groups its release put it in (members = ["@automation"])
    ended_members = {}
    ops += dropped_members(B, name, None, ended_members, why="uninstalled")
    from .install import dropped_public                    # "all" no longer sees the records its release made public
    ops += dropped_public(B, name, None, None, ended_members, why="uninstalled")
    ops.append({"op": "end", "id": installed["id"], "reason": "uninstalled"})
    said = {k: ended_members[k] for k in ("members_ended", "public_ended", "public_unread") if ended_members.get(k)}
    if dry_run:
        return dict({"package": name, "version": version, "ops": ops, "dry_run": True}, **said)
    answer = client.call("batch", {"ops": ops, "request_id": "uninstall-%s-%s" % (name, version)})
    return dict({"package": name, "version": version, "uninstalled": True, "ops": len(ops), "answer": answer}, **said)


def without_landing(planned):
    """The core lets no agent token land on "all" (S2, core/api/server.py): landing is a person's press. An agent's install
    writes everything else and says which Setup waits to be landed."""
    waits = [op for op in planned["ops"] if op.get("op") == "link" and op.get("kind") == LANDING]
    planned["ops"] = [op for op in planned["ops"] if op not in waits]
    if waits:
        planned["report"]["landing_waits"] = [op["dst"] for op in waits]
    return planned


def install(client, roots, name, dry_run=False, accept_misfits=(), out=None, land=True, brain=None, check=None, noted=None):
    """Plan, write, read back what was written. Returns what was done; ok when every op written reads back as written
    (wire.read_back: one bulk read of the records the ops touched, never a second plan). brain: a LiveBrain kept
    between installs (the hot loop); its reads stay true because every write through it is applied to it.
    check(plan, B): [why it must not be written] (pkg.hot: real data needs the operator's words); any, and nothing is written.
    noted: more fields for the install fact (the worktree's base, HEAD, whether it was dirty, the saved patch)."""
    sources = from_disk(*roots)
    took = Phases()
    B = brain or wire.LiveBrain(client).warm()
    took.mark("read")
    first = plan(name, sources(name), B, deps=sources, accept_misfits=accept_misfits)
    took.mark("plan")
    if not land:
        first = without_landing(first)
    if out:
        with open(out, "w") as f:
            json.dump(first, f, ensure_ascii=False, indent=1)
    done = {"package": first["report"]["package"], "version": first["report"]["version"], "digest": first["report"]["digest"],
            "plan": summary(first["report"]), "seconds": took.seconds}   # the same dict, filled in as each phase ends
    if first["report"].get("landing_waits"):
        done["landing_waits"] = first["report"]["landing_waits"]
    for key in ("unfinished", "no_owner", "absent"):    # what it needs that is not landed; what nobody declares, or is not here
        if first.get(key):
            done[key] = first[key]
    if waits_for(first):
        raise Refused(waits_for(first))
    if not first["ops"]:
        done["ok"] = True
        return done
    stop = check(first, B) if check else None
    took.mark("judge")
    if stop:
        raise Refused("%s %s needs the operator's words: %s" % (done["package"], done["version"], "; ".join(stop)))

    landing = [op for op in first["ops"] if op.get("op") == "link" and op.get("kind") == LANDING]
    rest = [op for op in first["ops"] if op not in landing]
    fact = install_fact(client, B, roots, name, first["report"], noted, first.get("scope")) if rest else None
    if fact and fact.get("op"):
        rest = rest + [fact.pop("op")]                  # in the install's own batch: installed and its fact land together
        done["fact"] = fact
    tail = tail_of(rest, B, name, done["package"], done["version"])
    rest, tail, later = wire.deferred(rest, tail)       # the unpublish ops: one a batch after it (wire.write_after), never in it
    written = (wire.write_bounded(client, rest, dry_run, install=land, tail=tail) if rest
               else {"sha256": None, "ops": 0, "bytes": 0, "dry_run": dry_run})
    if later and not dry_run:
        done["unpublish_after"] = wire.write_after(client, later, install=land)
        if done["unpublish_after"]["failed"]:           # never silent: on the line, and said
            done["unpublish_failed"] = done["unpublish_after"]["failed"]
            print("%s: %d older release(s) still seen by all, the next install ends them: %s" % (
                name, len(done["unpublish_failed"]), "; ".join(done["unpublish_failed"][:3])), file=sys.stderr, flush=True)
    took.mark("write")
    done["write"] = {k: written.get(k) for k in ("sha256", "ops", "bytes", "dry_run")}
    if written.get("parts"):
        done["write"]["parts"] = written["parts"]       # the core's bound split it (wire.write_bounded)
    if dry_run:                                         # it would write, nothing stopped it and the core took the dry batch
        done["ok"] = True
        return done

    written_ops = rest + landing
    bodies = wire.expected_bodies(written_ops, lambda i: (B.get(i) or {}).get("body"), B.caller)   # before B.apply: as read
    if rest:
        B.apply(rest, ((written.get("answer") or {}).get("results") or []))
    if landing:          # its own batch: the core answers 404 on a Setup the same batch makes
        from .hot import land_each                      # an install batch: the core lands on "all" only there (S7)
        _, failed = land_each(client, [(name, op) for op in landing])
        if failed:                                      # the records are in: said, and the next install of it lands it
            done.update(landed=False, refused="written, not landed: re-run lands (%s)" % failed[name])
            written_ops = rest
        else:
            done["landed"] = True
            B.apply(landing, [])                        # no answer to each op: what it touched is read again
        took.mark("land")
    retired = first["report"].get("retired")
    if retired:                                         # read back: each one ended, with its "retired by" fact
        done["retired"] = retired_read_back(retired, lambda i: wire.full_record(client, i, missing_ok=True, fact_kinds=RETIRED))
    copies = first["report"].get("copies_ended")
    if copies:                                          # read back: each hand-made copy ended, with its "replaced by" fact
        done["copies_ended"] = retired_read_back(copies, lambda i: wire.full_record(client, i, missing_ok=True, fact_kinds=RETIRED))
    done["after"] = wire.read_back(client, written_ops, bodies, B.caller)   # what was written, read back: not a second plan
    took.mark("read_back")
    done["ok"] = not done["after"]["differ"] and all(r["ended"] and r["fact"] for r in done.get("retired", []) + done.get("copies_ended", []))
    if done.get("landed") is False:
        done.update(whole=done["ok"], ok=False)
    return done


class Phases:
    """seconds each phase of one install took, by name, wall clock (monotonic): where an install's time goes"""
    def __init__(self):
        self.seconds, self.at = {}, time.monotonic()

    def mark(self, name):
        now = time.monotonic()
        self.seconds[name] = round(self.seconds.get(name, 0) + now - self.at, 2)
        self.at = now


MERGED = re.compile(r"Merge pull request #(\d+)")
INSTALL_FACT = "package_installed"


def tail_of(ops, B, name, package, version):
    """where a package's release, Installed record and its fact start in its ops: they go last and together (wire.write_bounded)"""
    marks = {B.sid("installed:" + name), B.sid("release:%s@%s" % (package, version))}
    return next((i for i, op in enumerate(ops) if op.get("key", "").startswith(("installed:", "release:"))
                 or marks & {op.get("id"), op.get("node"), op.get("src")}), len(ops))


def install_fact(client, B, roots, name, report, noted=None, scope=None):
    """Every install writes one fact on installed:<name>, in the install's own batch: the version it stamped, the commit it came
    from and the PRs merged into that package since the last install, so merged -> installed -> live shows per PR.
    Never fails the install: on any error it says why and the install goes on without it."""
    try:
        folder = folders(*roots).get(name)
        def git(*a):
            try:
                return subprocess.run(["git", "-C", folder, *a], capture_output=True, text=True).stdout.strip()
            except FileNotFoundError:                   # no git on this machine: as outside a work tree, no commit to name
                return ""
        commit = git("rev-parse", "HEAD")
        installed = B.read("installed:" + name)
        previous = None
        if installed:
            try:
                node = client.call("get_node", {"id": installed["id"], "include": "facts", "fact_kinds": INSTALL_FACT,
                                                "facts_limit": 5})
                for fact in (node.get("facts") or []):
                    body = fact.get("body") if isinstance(fact.get("body"), dict) else json.loads(fact.get("body") or "{}")
                    if body.get("kind") == INSTALL_FACT and body.get("commit"):
                        previous = previous or body["commit"]
            except Exception:
                pass
        span = [previous + "..HEAD"] if previous else ["-n", "1"]
        subjects = git("log", "--first-parent", "--format=%s", *span, "--", ".").splitlines()
        prs = sorted({int(m.group(1)) for line in subjects for m in [MERGED.search(line)] if m})
        body = {"kind": INSTALL_FACT, "package": report["package"], "version": report["version"], "digest": report["digest"],
                "commit": commit, "prs": prs, "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                **({k: scope[k] for k in ("shapes", "fit_shapes", "read", "clean", "parts", "parts_count", "whole_at") if k in scope} if scope else {}),
                **(noted or {})}
        top = git("rev-parse", "--show-toplevel") or folder
        op = {"op": "fact", "node": B.sid("installed:" + name), "body": body,
              "source": "git:%s:%s" % (commit[:12] or "nogit", os.path.relpath(folder, top))}
        return {"op": op, "prs": prs, "commit": commit[:12], "version": report["version"]}
    except Exception as e:
        return {"written": False, "why": "%s: %s" % (type(e).__name__, e)}


def summary(report):
    return {"created": report["created"], "changed": report["changed"], "unchanged": len(report["unchanged"]),
            "made_substrate": len(report.get("made_substrate", [])), "unowned": report.get("unowned", {}),
            "unreconciled": report.get("unreconciled", {}),
            **({"default_updated": report["default_updated"]} if report.get("default_updated") else {}),
            **{k: report[k] for k in ("access", "held", "held_automations", "retired", "retire_kept", "retire_unread", "copies_ended", "copies_kept") if report.get(k)}}   # what the release carries but the core cannot run yet   # a once-seeded record's owned fields the package moved on


def options(args):
    """--flag value pairs, the flags without a value, and the positional words"""
    flags, named, words, i = {"--dry-run", "--no-land", "--branch"}, {}, [], 0
    while i < len(args):
        if args[i] in flags:
            named[args[i]] = True
            i += 1
        elif args[i].startswith("--"):
            named[args[i]] = args[i + 1]
            i += 2
        else:
            words.append(args[i])
            i += 1
    return named, words


def main(args):
    if not args or args[0] not in ("build", "signin", "whoami", "install", "uninstall"):
        raise SystemExit(__doc__)
    verb = args[0]
    if "PKG_PREP_FD" in os.environ and verb != "install":
        raise SystemExit("preparation descriptor only supported for install")
    if verb == "install":                               # the one install path: pkg/hot.py
        from .hot import main as install_main
        return install_main(args[1:])
    named, words = options(args[1:])

    if verb == "build":
        *roots, name = words
        print(compile_package(from_disk(*roots), name)["release.json"].decode())
        return 0

    origin = wire.brain_origin(named.get("--brain"))
    if verb == "signin":
        wire.signin(origin, timeout=int(named.get("--timeout", 900)))
        print(json.dumps({"signed_in": origin}))
        return 0

    client = wire.Mcp(origin).open()
    if verb == "whoami":
        print(json.dumps({"caller": client.call("whoami", {})["caller"]}))
        return 0

    if verb == "uninstall":
        done = uninstall(client, words[-1], bool(named.get("--dry-run")))
        print(json.dumps(done, ensure_ascii=False, indent=1))
        return 0

    return 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Refused as e:
        sys.exit("REFUSED: %s" % e)
    except wire.Refused as e:
        sys.exit("REFUSED by the brain: %s" % e)
