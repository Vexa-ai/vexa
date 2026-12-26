"""Which people the agent works for, and its threads for each of them."""
import os
import threading
import uuid

from core.api.runs.agent.chat import Dialogue
from core.api.runs.agent.live_notes import Listener
from core.api.runs.agent.research import Research
from core.api.runs.agent.tasks import task_pool
from core.api.runs.agent.written import Written

# The tools whose jobs this process does for the people it works for: the core offers them only then.
SESSION_TOOLS = ("dispatch_mcp_task", "request_web_update", "request_chat", "request_brain_chat")


def session_workers():
    """{person: the tools the agent answers for them}, from LIVE_AGENT_PEOPLE (person ids, separated by spaces)"""
    people = os.environ.get("LIVE_AGENT_PEOPLE", "").split()
    if people and not os.environ.get("BRAIN_OPERATOR"):     # without it the API runs no worker, and the agent would not start
        raise ValueError("LIVE_AGENT_PEOPLE needs BRAIN_OPERATOR")
    return {p: SESSION_TOOLS for p in people}


def start(core):
    people = []
    for raw in set(os.environ.get("LIVE_AGENT_PEOPLE", "").split()):
        person = str(uuid.UUID(raw))
        if person == core.seedkeys.OPERATOR:
            raise ValueError("personal account required")
        people.append(person)
    written = {person: Written(core.changes, person) for person in people}   # each entry is checked before any thread starts
    for person in people:
        threading.Thread(target=Listener(core, person).poll, args=(written[person],), daemon=True).start()
        threading.Thread(target=Research(core, person).poll, args=(written[person],), daemon=True).start()
        threading.Thread(target=Dialogue(core, person).poll, args=(written[person],), daemon=True).start()

    if people:
        threading.Thread(target=task_pool, args=(core, written), daemon=True).start()
