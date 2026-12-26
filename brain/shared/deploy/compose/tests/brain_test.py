"""python3 brain/shared/deploy/compose/tests/brain_test.py: `./brain packages` with a stand-in for docker.

The script is copied into a git clone of its own, with a `docker` on PATH that only writes down what it is asked. It checks which
packages `packages` hands to the installer when none are named, and what it tells a person to do next.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "brain")
DOCKER = """#!/bin/sh
printf '%s\\n' "$*" >> "$DOCKER_LOG"
[ "$1 $2" = "compose version" ] && echo 2.29.0
exit 0
"""
bad = 0


def check(name, good, got=None):
    global bad
    if not good:
        bad += 1
    print(("ok   " if good else "FAIL ") + name + ("" if good else " " + repr(got)))


def run(env_lines, *args):
    """(what the script printed, what docker was asked)"""
    top = tempfile.mkdtemp()
    try:
        folder = os.path.join(top, "brain", "shared", "deploy", "compose")
        os.makedirs(folder)
        shutil.copy(SCRIPT, folder)
        with open(os.path.join(folder, ".env"), "w") as f:
            f.write("".join(line + "\n" for line in env_lines))
        bin_ = os.path.join(top, "bin")
        os.makedirs(bin_)
        with open(os.path.join(bin_, "docker"), "w") as f:
            f.write(DOCKER)
        os.chmod(os.path.join(bin_, "docker"), 0o755)
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", top], check=True)
        subprocess.run(git + ["-C", top, "add", "-A", "brain"], check=True)
        subprocess.run(git + ["-C", top, "commit", "-qm", "t"], check=True)
        log = os.path.join(top, "docker.log")
        env = dict(os.environ, PATH=bin_ + os.pathsep + os.environ["PATH"], DOCKER_LOG=log)
        done = subprocess.run(["bash", os.path.join(folder, "brain"), "packages", *args], env=env, capture_output=True, text=True)
        asked = open(log).read() if os.path.exists(log) else ""
        return done.stdout + done.stderr, asked
    finally:
        shutil.rmtree(top)


ORIGIN = "BRAIN_ORIGIN=https://localhost:8443"
said, asked = run([ORIGIN, "BRAIN_PACKAGES=base shell jobs people sales"])
check("no names given: the packages BRAIN_PACKAGES names go to the installer", "PKG_NAMES=base shell jobs people sales" in asked, asked)
said, asked = run([ORIGIN])
check("no names and no BRAIN_PACKAGES: base shell starter", "PKG_NAMES=base shell starter" in asked, asked)
said, asked = run([ORIGIN, "BRAIN_PACKAGES=base shell starter"], "base", "shell", "jobs", "people", "hiring")
check("names given: those, whatever BRAIN_PACKAGES says", "PKG_NAMES=base shell jobs people hiring" in asked, asked)

said, _ = run([ORIGIN, "BRAIN_SIGNIN_LINK="])
check("no sign-in in the browser: it does not send the person to the page, and names the token",
      "/panel" not in said and "./brain token" in said, said)
said, _ = run([ORIGIN, "BRAIN_SIGNIN_LINK=1"])
check("sign-in by link: it says to open the page", "Open https://localhost:8443/panel" in said, said)
said, _ = run([ORIGIN, "BRAIN_GOOGLE_CLIENT_ID=client", "BRAIN_GOOGLE_HD=example.com"])
check("Google sign-in for a domain: it says to open the page", "Open https://localhost:8443/panel" in said, said)
said, _ = run([ORIGIN, "BRAIN_GOOGLE_CLIENT_ID=client"])
check("Google sign-in by invite only: it names the empty invite list and the token, not the page",
      "/panel" not in said and "invite list" in said and "./brain token" in said, said)

print("compose brain " + ("FAILED %d" % bad if bad else "passed"))
sys.exit(1 if bad else 0)
