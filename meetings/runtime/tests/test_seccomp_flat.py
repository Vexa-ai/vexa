"""The flat form of the bots' seccomp profile, as a node's container runtime reads it (vexa_runtime.backends.process.seccomp_flat)."""
import copy
import hashlib
import json
import subprocess
import sys

import pytest

from vexa_runtime.backends.process import seccomp_flat, userns

with open(userns.PROFILE_PATH, encoding="utf-8") as f:
    SOURCE = json.load(f)


#: The flat profile for amd64 as the command prints it. It changes only with seccomp-userns.json or the form itself.
AMD64_SHA256 = "de6af19eec9173ef92cb68c047e9e30afd0d9b40f1b86bd6e4d2cf33709a2a3b"


def _rules(profile, name):
    return [r for r in profile["syscalls"] if name in r["names"]]


@pytest.mark.parametrize("arch,native", [("amd64", "SCMP_ARCH_X86_64"), ("arm64", "SCMP_ARCH_AARCH64")])
def test_the_flat_form_passes_its_check(arch, native):
    p = seccomp_flat.flat(SOURCE, arch)
    assert seccomp_flat.check(p) == []
    assert p["architectures"][0] == native


def test_the_source_as_it_is_does_not():
    wrong = "\n".join(seccomp_flat.check(SOURCE))
    for name in ("includes", "archMap", "mount:", "setns:", "bpf:", "fsconfig:", "clone3:"):
        assert name in wrong


def test_every_call_given_with_a_capability_is_in_the_list():
    with_cap = {n for r in SOURCE["syscalls"] if (r.get("includes") or {}).get("caps") for n in r["names"]}
    without = {n for r in SOURCE["syscalls"] if not (r.get("includes") or {}).get("caps") for n in r["names"]}
    assert with_cap - without == seccomp_flat.WITH_A_CAPABILITY
    assert not seccomp_flat.TO_NOBODY & (with_cap | without)


def test_the_architectures_own_calls():
    amd, arm = seccomp_flat.flat(SOURCE, "amd64"), seccomp_flat.flat(SOURCE, "arm64")
    assert _rules(amd, "arch_prctl") and not _rules(arm, "arch_prctl")
    assert _rules(arm, "set_tls") and not _rules(amd, "set_tls")


def test_an_old_kernel_gets_no_ptrace():
    assert not _rules(seccomp_flat.flat(SOURCE, "amd64", "4.7"), "ptrace")
    assert _rules(seccomp_flat.flat(SOURCE, "amd64", "4.8"), "ptrace")


@pytest.mark.parametrize("where", ["profile", "rule", "condition"])
def test_a_field_it_does_not_know_is_an_error(where):
    p = copy.deepcopy(SOURCE)
    {"profile": p, "rule": p["syscalls"][0], "condition": p["syscalls"][0].setdefault("includes", {})}[where]["new"] = 1
    with pytest.raises(ValueError):
        seccomp_flat.flat(p)


@pytest.mark.parametrize("spoil,says", [
    (lambda p: p["syscalls"][0]["names"].append("setns"), "setns: has a rule"),
    (lambda p: p["syscalls"][0]["names"].append("clone3"), "clone3: two rules"),
    (lambda p: p["syscalls"].remove(_rules(p, "clone3")[0]), "clone3: not answered"),
    (lambda p: p["syscalls"].remove(_rules(p, "unshare")[0]), "unshare: not allowed"),
    (lambda p: p.update(defaultAction="SCMP_ACT_ALLOW"), "without a rule is not refused"),
    (lambda p: p.update(architectures=[]), "no architecture"),
])
def test_the_check_is_loud(spoil, says):
    p = seccomp_flat.flat(SOURCE)
    spoil(p)
    assert says in "\n".join(seccomp_flat.check(p))


def _run(*args, cwd):
    """The file on its own, as `python3 seccomp_flat.py …` with no package and no site-packages."""
    return subprocess.run([sys.executable, "-I", "-S", seccomp_flat.__file__, *args], cwd=cwd, capture_output=True)


def test_run_as_a_file_it_prints_the_same_bytes_for_amd64(tmp_path):
    done = _run("flat", userns.PROFILE_PATH, "amd64", cwd=tmp_path)
    assert (done.returncode, done.stderr) == (0, b"")
    assert hashlib.sha256(done.stdout).hexdigest() == AMD64_SHA256
    assert done.stdout.decode() == json.dumps(seccomp_flat.flat(SOURCE), indent="\t") + "\n"
    printed = tmp_path / "flat.json"
    printed.write_bytes(done.stdout)
    assert _run("check", str(printed), cwd=tmp_path).returncode == 0


@pytest.mark.parametrize("args,code", [
    (("flat", userns.PROFILE_PATH, "riscv64"), 1),
    (("check", userns.PROFILE_PATH), 1),
    (("check", userns.PROFILE_PATH, "amd64"), 2),
    (("flat",), 2),
])
def test_a_call_that_gives_no_profile_prints_none_and_says_why(args, code, tmp_path):
    done = _run(*args, cwd=tmp_path)
    assert done.returncode == code and done.stdout == b"" and done.stderr
    assert b"Traceback" not in done.stderr


def test_an_errno_of_zero_is_kept():
    p = copy.deepcopy(SOURCE)
    p["syscalls"].append({"names": ["made_up"], "action": "SCMP_ACT_ERRNO", "errnoRet": 0})
    assert _rules(seccomp_flat.flat(p), "made_up") == [{"names": ["made_up"], "action": "SCMP_ACT_ERRNO", "errnoRet": 0}]
