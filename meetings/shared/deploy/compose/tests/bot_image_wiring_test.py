"""`make up` pulls the bot image that .env names, and the check after it looks for that same image
(offline — the Makefile runs with a stand-in for docker)."""
from __future__ import annotations

import os
import re
import subprocess

import pytest
from compose_file import COMPOSE

HERE = COMPOSE.parent
EXAMPLE = (HERE / ".env.example").read_text()
RELEASE = re.search(r"^IMAGE_TAG=(\S+)", EXAMPLE, flags=re.M).group(1)
BOT = f"vexaai/vexa-bot:{RELEASE}"
#: Holds the images in $HERE_ARE, writes down what is pulled, and starts no stack.
DOCKER = """#!/bin/sh
case "$1 $2" in
  "version "*) echo 28.0.0 ;;
  "image inspect") case " $HERE_ARE " in *" $3 "*) ;; *) exit 1 ;; esac ;;
  "pull "*) echo "PULLED $2" ;;
  "compose "*) case " $* " in *" up "*) exit 1 ;; esac ;;
esac
"""


@pytest.fixture
def make(tmp_path):
    def run(target: str, *images: str, env: str = EXAMPLE, **more):
        for name, text in (("docker", DOCKER), ("mint-dev-env.sh", "#!/bin/sh\n")):
            (tmp_path / name).write_text(text)
            (tmp_path / name).chmod(0o755)
        (tmp_path / "Makefile").write_text((HERE / "Makefile").read_text())
        (tmp_path / ".env.example").write_text(EXAMPLE)
        (tmp_path / ".env").write_text(env)
        inherited = {k: v for k, v in os.environ.items() if k not in ("IMAGE_TAG", "BROWSER_IMAGE", "MAKEFLAGS", "MFLAGS")}
        return subprocess.run(["make", target, f"REPO_ROOT={HERE.parents[3]}"], cwd=tmp_path, capture_output=True, text=True,
                              env={**inherited, "PATH": f"{tmp_path}:{os.environ['PATH']}", "HERE_ARE": " ".join(images), **more})
    return run


def test_the_shipped_settings_with_their_bot_image_here_say_nothing(make):
    r = make("_bot_check", BOT)
    assert (r.returncode, r.stdout) == (0, ""), r.stdout + r.stderr


def test_a_missing_bot_image_warns_with_the_name_to_pull(make):
    r = make("_bot_check")
    assert r.returncode == 0 and f"docker pull {BOT}\n" in r.stdout and "FAIL TO JOIN" in r.stdout
    assert make("_bot_check", BOT_CHECK_STRICT="1").returncode != 0


@pytest.mark.parametrize("line, shell, image", [
    ("BROWSER_IMAGE=vexaai/vexa-bot:${IMAGE_TAG}  # the bot", {}, BOT),
    ("BROWSER_IMAGE=vexaai/vexa-bot:${IMAGE_TAG}", {"IMAGE_TAG": "v9.9.9"}, "vexaai/vexa-bot:v9.9.9"),
    ("BROWSER_IMAGE=vexaai/vexa-bot:v1.2.3", {}, "vexaai/vexa-bot:v1.2.3"),
])
def test_up_pulls_the_image_the_check_looks_for(make, line, shell, image):
    env = re.sub(r"^BROWSER_IMAGE=.*$", lambda _: line, EXAMPLE, flags=re.M)
    assert f"PULLED {image}\n" in make("up", env=env, **shell).stdout
    assert make("_bot_check", image, env=env, **shell).stdout == ""


def test_an_image_of_your_own_is_looked_for_and_never_pulled(make):
    env = re.sub(r"^BROWSER_IMAGE=.*$", "BROWSER_IMAGE=vexa/vexa-bot:dev", EXAMPLE, flags=re.M)
    assert "PULLED" not in make("up", env=env).stdout
    assert "looks locally-built" in make("_bot_check", env=env).stdout
