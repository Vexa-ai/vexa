"""Which people the agent works for, and its threads for each of them."""
import os
import threading
import uuid

from core.api.agent.chat import Dialogue
from core.api.agent.live_notes import Listener
from core.api.agent.research import Research
from core.api.agent.tasks import task_pool
from core.api.agent.written import Written

# The tools whose jobs this process does for the people it works for: the core offers them only then.
SESSION_TOOLS = ("dispatch_mcp_task", "request_web_update", "request_chat", "request_brain_chat")


def people(operator=None):
    """the people the agent works for, from LIVE_AGENT_PEOPLE (person ids, separated by spaces), each once, never the operator"""
    out = []
    for raw in dict.fromkeys(os.environ.get("LIVE_AGENT_PEOPLE", "").split()):
        person = str(uuid.UUID(raw))
        if operator and person == operator:
            raise ValueError("personal account required")
        out.append(person)
    return out


def session_workers():
    """{person: the tools the agent answers for them}"""
    them = people()
    if them and not os.environ.get("BRAIN_OPERATOR"):     # without it the API runs no worker, and the agent would not start
        raise ValueError("LIVE_AGENT_PEOPLE needs BRAIN_OPERATOR")
    return {p: SESSION_TOOLS for p in them}


def start(core):
    them = people(core.seedkeys.OPERATOR)
    written = {person: Written(core.changes, person) for person in them}   # each entry is checked before any thread starts
    for person in them:
        threading.Thread(target=Listener(core, person).poll, args=(written[person],), daemon=True).start()
        threading.Thread(target=Research(core, person).poll, args=(written[person],), daemon=True).start()
        threading.Thread(target=Dialogue(core, person).poll, args=(written[person],), daemon=True).start()

    if them:
        threading.Thread(target=task_pool, args=(core, written), daemon=True).start()
