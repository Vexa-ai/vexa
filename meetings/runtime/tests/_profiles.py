"""Runnables for the backend tests: the shipped meeting bot with a test image, and a worker that asks
for everything a profile can carry (a network of its own, a forwarded setting, credentials,
capabilities), so each backend is held to the profile data and not to one kind of workload."""
from __future__ import annotations

from dataclasses import replace

from vexa_runtime import default_registry
from vexa_runtime.profiles.runnable import CLASS_LABEL, CredentialFile, Runnable

WORKER_CAPABILITIES = ("CHOWN", "SETGID", "SETUID")


def worker(image: str = "img") -> Runnable:
    return Runnable(image=image, command=["true"], labels={CLASS_LABEL: "worker"},
                    network_env="TEST_WORKER_NETWORK", forward_env=("TEST_WORKER_BUDGET",),
                    credential_mounts=True,
                    credential_files=(CredentialFile("/host/auth.json", "/creds/auth.json", ".creds/auth.json"),),
                    credential_env={"CRED_HOME": "/creds"}, capabilities=WORKER_CAPABILITIES)


def bot(image: str = "bot:1") -> Runnable:
    return replace(default_registry().get("meeting-bot").runnable, image=image)
