"""With which keys do many people ask at once?   With keys of the machine, a day long. Runs beside the Brain, where the machine's key is."""
import concurrent.futures
import os
import subprocess
import tempfile

AT_ONCE = 8             # each is a program of its own on the machine


def keys_of(accounts):
    """A key for each of these Accounts, by the command that makes one on a real machine: with it one comes in as that person."""
    with tempfile.TemporaryDirectory() as folder, concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(lambda account: one(account, os.path.join(folder, account)), accounts))


def one(account, file):
    subprocess.run(["python", "-B", "-m", "core.api.server.command", "key", "--for", account, "--what", "machine", "--days", "1", "--into", file],
                   cwd="/app", stdout=subprocess.DEVNULL, check=True, timeout=120)
    with open(file) as key:
        return key.read()
