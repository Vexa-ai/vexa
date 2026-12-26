"""An installation from an older release stops while something old would stay alive under this one (old-install.sh)."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2]
SCRIPT = DEPLOY / "storage" / "old-install.sh"
#: What 0.13.0 and 0.13.1 shipped in .env.example, after `make up` has made the missing keys.
OLD_ENV = "DB_PASSWORD=postgres\nMINIO_ENDPOINT=minio:9000\nMINIO_BUCKET=vexa\n"
DATABASE, OLD, NEW = "p_postgres-data", "p_minio-data", "p_storage-data"


@pytest.fixture
def start(tmp_path):
    def run(env: str, *volumes: str, **more):
        (tmp_path / "docker").write_text("#!/bin/sh\nprintf '%s\\n' " + " ".join(volumes) + "\n")
        (tmp_path / "docker").chmod(0o755)
        (tmp_path / ".env").write_text(env)
        return subprocess.run([str(SCRIPT), str(tmp_path / ".env"), OLD, NEW, "make copy", "make up"],
                              capture_output=True, text=True,
                              env={"PATH": f"{tmp_path}:/usr/bin:/bin", "DATABASE_VOLUME": DATABASE, **more})
    return run


def test_an_installation_of_0_13_0_stops_with_both_steps(start):
    r = start(OLD_ENV, DATABASE, OLD)
    assert r.returncode == 1
    for said in ("rotate-db-password", OLD, "make copy", "MINIO_ENDPOINT=storage:9000", "make up OLD_RECORDINGS=leave"):
        assert said in r.stdout


def test_leaving_the_recordings_does_not_leave_the_published_password(start):
    r = start(OLD_ENV, DATABASE, OLD, OLD_RECORDINGS="leave")
    assert r.returncode == 1 and "DB_PASSWORD" in r.stdout and "MinIO" not in r.stdout
    assert start(OLD_ENV.replace("=postgres", "=made"), DATABASE, OLD, OLD_RECORDINGS="leave").returncode == 0


@pytest.mark.parametrize("env, volumes", [
    ("DB_PASSWORD=made\n", ()),                                                       # a new installation
    ("DB_PASSWORD=made\n", (DATABASE, NEW)),                                          # one that never had MinIO
    ("DB_PASSWORD=made\n", (DATABASE, OLD, NEW)),                                     # the new storage is in use
    ("DB_PASSWORD=made\nS3_ENDPOINT=https://s3.example.com\n", (DATABASE, OLD)),      # recordings elsewhere
    ("DB_PASSWORD=made\nMINIO_ENDPOINT=s3.example.com:443\n", (DATABASE, OLD)),
    ("DB_PASSWORD=postgres\n", ()),                                                   # no data yet: postgres itself refuses it
])
def test_the_others_start(start, env, volumes):
    r = start(env, *volumes)
    assert (r.returncode, r.stdout) == (0, "")


RELEASE = re.search(r"^IMAGE_TAG=(.+)$", (DEPLOY / "compose" / ".env.example").read_text(), flags=re.M).group(1)
BOT = "BROWSER_IMAGE=vexaai/vexa-bot:"


@pytest.mark.parametrize("line, fix", [
    ("IMAGE_TAG=v012", f"IMAGE_TAG={RELEASE}"),
    ("IMAGE_TAG=v0.12.28", f"IMAGE_TAG={RELEASE}"),
    ("IMAGE_TAG=0.13.1  # pinned", f"IMAGE_TAG={RELEASE}"),
    (BOT + "v012", BOT + "${IMAGE_TAG}"),
    (BOT + "v0.12.5@sha256:0a1b", BOT + "${IMAGE_TAG}"),
    (BOT + "dev", BOT + "${IMAGE_TAG}"),
    ("BROWSER_IMAGE=docker.io/vexaai/vexa-bot", BOT + "${IMAGE_TAG}"),
])
def test_an_image_from_before_0_14_stops_with_the_line_to_set(start, line, fix):
    r = start(line + "\n")
    assert r.returncode == 1 and f"set: {fix}\n" in r.stdout and line.split("  #")[0] in r.stdout


@pytest.mark.parametrize("line", ["BROWSER_IMAGE=vexaai/vexa-bot@sha256:0a1b",
                                  "BROWSER_IMAGE=docker.io/vexaai/vexa-bot@sha256:0a1b"])
def test_our_bot_pinned_by_its_digest_alone_stops_and_asks_for_its_tag(start, line):
    """A digest does not say the release: the start asks for the tag in front of it, and does not call the image old."""
    r = start(line + "\n")
    assert r.returncode == 1 and "digest alone" in r.stdout and "names a Vexa image from before 0.14" not in r.stdout
    assert "set: BROWSER_IMAGE=vexaai/vexa-bot:<its tag>@sha256:0a1b\n" in r.stdout


@pytest.mark.parametrize("line", [
    f"IMAGE_TAG={RELEASE}", "IMAGE_TAG=dev", "IMAGE_TAG=v0.14.0", "IMAGE_TAG=v0.15.0", "IMAGE_TAG=v0.130.0",
    BOT + "${IMAGE_TAG}", BOT + "v0.15.0", BOT + RELEASE, "BROWSER_IMAGE=vexa/vexa-bot:dev",
    "BROWSER_IMAGE=registry.example.com/vexa-bot:v0.12.5", "BROWSER_IMAGE=registry.example.com/vexa-bot@sha256:0a1b",
])
def test_this_release_and_an_image_of_your_own_start(start, line):
    r = start(line + "\n")
    assert (r.returncode, r.stdout) == (0, "")


def test_the_shell_wins_over_the_file_as_it_does_for_compose(start):
    assert start("IMAGE_TAG=v012\n", IMAGE_TAG="dev").returncode == 0
    assert start("IMAGE_TAG=v0.15.0\n", IMAGE_TAG="v012").returncode == 1


def test_lite_reads_the_file_alone_and_starts_no_bot_image(start):
    assert start(BOT + "v012\n", DATABASE_VOLUME="", IMAGE_TAG="v012").returncode == 0
    assert start("IMAGE_TAG=v012\n", DATABASE_VOLUME="").returncode == 1


@pytest.mark.parametrize("line", ["INTERNAL_API_SECRET=vexa-internal-secret", "NEXTAUTH_SECRET=dev-nextauth-secret"])
def test_a_published_secret_stops(start, line):
    r = start(line + "\n")
    assert r.returncode == 1 and f"Empty the line ({line.split('=')[0]}=)" in r.stdout
    assert start(line.split("=")[0] + "=\n").returncode == 0


COMPOSE = (DEPLOY / "compose" / "docker-compose.yml").read_text()


@pytest.mark.parametrize("old, new, says", [
    ("TERMINAL_PORT", "DASHBOARD_PORT", "port 13000"),
    ("DASHBOARD_URL", "NEXTAUTH_URL", "sign-in links"),
    ("DASHBOARD_PUBLIC_API_URL", "VEXA_PUBLIC_API_URL", "at localhost"),
    ("DASHBOARD_PUBLIC_WS_URL", "VEXA_PUBLIC_API_URL", "live transcript"),
    ("DASHBOARD_ALLOW_REGISTRATIONS", "ALLOW_REGISTRATIONS", "nobody new can sign up"),
    ("TERMINAL_TRUSTED_PROXIES", "DASHBOARD_TRUSTED_PROXIES", "one client"),
    ("TERMINAL_BOT_NAME", "DEFAULT_BOT_NAME", "called Vexa"),
])
def test_a_setting_with_a_new_name_is_named_and_the_start_goes_on(start, old, new, says):
    r = start(f"{old}=x\n")
    assert r.returncode == 0 and r.stdout.startswith(f"NOTE: {old} is now {new}: ") and says in r.stdout
    assert start(f"{old}=x\n{new}=y\n").stdout == start(f"{old}=\n").stdout == ""
    assert start(f"{old}=x\n", DATABASE_VOLUME="").stdout == "", "Lite never read these"
    assert "${" + new in COMPOSE and "${" + old not in COMPOSE


def test_the_agents_settings_are_one_line_with_no_value(start):
    r = start("ANTHROPIC_API_KEY=a-key\nVEXA_LLM_MODEL=\nVEXA_MAIL_ADDR=a@example.com\nVEXA_MAIL_SMTP_HOST=mail\n"
              "VEXA_FLOWS_MAIL_BODY_MAX=9\n#OPENAI_API_KEY=b\nVEXA_RUNNER=codex\n")
    assert (r.returncode, r.stdout) == (0, "NOTE: these left with the agent and do nothing now: "
                                        "ANTHROPIC_API_KEY, VEXA_FLOWS_MAIL_BODY_MAX, VEXA_MAIL_ADDR, VEXA_RUNNER\n")


def test_no_setting_this_release_reads_is_called_the_agents(start):
    read = sorted(set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", COMPOSE)) - {"IMAGE_TAG", "BROWSER_IMAGE"})
    assert "VEXA_MAIL_SMTP_HOST" in read
    assert start("".join(f"{key}=x\n" for key in read)).stdout == ""


def test_a_new_lite_installs_this_release():
    lite = (DEPLOY / "lite" / "Makefile").read_text()
    assert "IMAGE_TAG=$(RELEASE_TAG)" in lite and "IMAGE_TAG:-v012" not in lite


def test_both_makefiles_ask_before_anything_starts():
    lite = (DEPLOY / "lite" / "Makefile").read_text()
    needs = re.search(r"^up: (.*)$", lite, flags=re.M).group(1).split()
    assert needs.index("old-install") < needs.index("storage-up")
    compose = (DEPLOY / "compose" / "Makefile").read_text()
    for target, first in (("up", "$(COMPOSE) pull"), ("dev", "$(COMPOSE) up -d --build")):
        recipe = re.search(rf"^{target}:\n((?:\t.*\n)+)", compose, flags=re.M).group(1)
        assert recipe.index("mint-dev-env.sh") < recipe.index("_old_install") < recipe.index(first)
    rotate = re.search(r"^rotate-db-password:\n((?:\t.*\n)+)", compose, flags=re.M).group(1)
    assert rotate.index("_old_install") < rotate.index("$(COMPOSE) up -d --no-build\n")
