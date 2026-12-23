"""Everything the chart runs out of an image must be in that image.

Reads a rendered chart on stdin. For each container of an image this repository builds, every Python
module its command starts (`python -m …`) and every path under /app it names must be a file or a folder
that the image's Dockerfile copies from the repository. A service that moves its code and leaves the
chart behind fails here, and not in a cluster.

    helm template … | python3 image_paths.py
"""
import pathlib
import posixpath
import re
import shlex
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[5]
#: image name -> its Dockerfile and the folder it is built from
IMAGES = {
    "vexa-admin-api": ("meetings/identity/Dockerfile", "."),
    "vexa-runtime": ("meetings/runtime/Dockerfile", "."),
    "vexa-meeting-api": ("meetings/meeting-api/Dockerfile", "."),
    "vexa-gateway": ("meetings/gateway/Dockerfile", "."),
    "vexa-mcp": ("meetings/clients/mcp/Dockerfile", "meetings/clients/mcp"),
    "vexa-dashboard": ("meetings/clients/dashboard/Dockerfile", "meetings/clients/dashboard"),
    "vexa-agent-api": ("core/agent/services/agent-api/Dockerfile", "."),
    "vexa-flows": ("core/flows/Dockerfile", "."),
    "vexa-crm": ("core/crm/Dockerfile", "core/crm"),
    "vexa-signals": ("core/signals/Dockerfile", "core/signals"),
    "vexa-credential-broker": ("core/agent/services/credential-broker/Dockerfile", "core/agent/services/credential-broker"),
}
MODULE = re.compile(r"\bpython3?\s+-m\s+([A-Za-z_][\w.]*)")
PATH = re.compile(r"(?<![\w./-])/app/[\w./-]*[\w]")


class Image:
    """What the last stage of a Dockerfile copies from the repository, and where Python looks in it."""

    def __init__(self, dockerfile, context):
        self.copies, self.python_path, workdir = [], [], "/"
        base = (ROOT / context).resolve()
        text = re.sub(r"\\\n(\s*#.*\n)*", " ", (ROOT / dockerfile).read_text())
        for line in text.splitlines():
            word, _, rest = line.strip().partition(" ")
            if word == "FROM":
                self.copies, self.python_path, workdir = [], [], "/"
            elif word == "WORKDIR":
                workdir = posixpath.join(workdir, rest.strip())
            elif word == "ENV":
                found = re.search(r"\bPYTHONPATH=(\S+)", rest)
                if found:
                    self.python_path = found[1].split(":")
            elif word == "COPY" and "--from=" not in rest:
                *sources, target = [w for w in shlex.split(rest) if not w.startswith("--")]
                into = target.endswith("/") or target == "." or len(sources) > 1
                target = posixpath.normpath(posixpath.join(workdir, target))
                for source in sources:
                    here = base / source
                    self.copies.append((posixpath.join(target, here.name) if into and here.is_file() else target, here))
        self.python_path.append(workdir)

    def has(self, path):
        for target, source in self.copies:
            if path == target or target.startswith(path + "/"):
                if source.exists():
                    return True
            elif path.startswith(target.rstrip("/") + "/") and (source / posixpath.relpath(path, target)).exists():
                return True
        return False

    def starts(self, module):
        inside = module.replace(".", "/")
        return any(self.has(f"{p}/{inside}.py") or self.has(f"{p}/{inside}/__main__.py") for p in self.python_path)


def containers(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("containers", "initContainers"):
                yield from value or []
            else:
                yield from containers(value)
    elif isinstance(node, list):
        for value in node:
            yield from containers(value)


def main():
    images, bad, seen = {}, [], 0
    for doc in yaml.safe_load_all(sys.stdin):
        for c in containers(doc):
            name = re.split(r"[:@]", c["image"].rsplit("/", 1)[-1])[0]
            words = " ".join(map(str, (c.get("command") or []) + (c.get("args") or [])))
            modules, paths = MODULE.findall(words), PATH.findall(words)
            if not (modules or paths) or "vexaai/" not in c["image"]:
                continue
            who = f"{doc['kind']} {doc['metadata']['name']}, container {c['name']}, image {name}"
            if name not in IMAGES:
                bad.append(f"{who}: name its Dockerfile in IMAGES")
                continue
            if name not in images:
                images[name] = Image(*IMAGES[name])
            image = images[name]
            for module in modules:
                seen += 1
                if not image.starts(module):
                    bad.append(f"{who}: the image has no module {module}")
            for path in paths:
                seen += 1
                if not image.has(path):
                    bad.append(f"{who}: the image has no {path}")
    if not seen:
        bad.append("no module or path was found to check")
    print("\n".join(bad) or f"{seen} modules and paths are in their images")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
