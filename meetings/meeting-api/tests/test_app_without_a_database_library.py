"""The app is made on stand-ins with no SQLAlchemy installed: other suites drive it that way (the gateway's
conformance tests), and only ``sql`` files and the start of the service may need the library."""
import subprocess
import sys

BLOCKED = """
import sys
sys.modules["sqlalchemy"] = None
from vexa_meeting_api import create_app
import vexa_meeting_api.outputs.transcripts.fakes
create_app()
"""


def test_the_app_is_made_without_sqlalchemy():
    done = subprocess.run([sys.executable, "-c", BLOCKED], capture_output=True, text=True,
                          env={"PYTHONPATH": ":".join(p for p in sys.path if p), "PATH": ""})
    assert done.returncode == 0, done.stderr[-2000:]
