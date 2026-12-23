"""Which people the agent works for, and its threads for each of them."""
import os
import threading
import uuid

from agent.chat import Dialogue
from agent.live_notes import Listener
from agent.research import Research
from agent.tasks import task_pool

# The tools whose jobs this process does for the people it works for: the core offers them only then.
SESSION_TOOLS = ("dispatch_mcp_task", "request_web_update", "request_chat", "request_brain_chat")


def session_workers():
    """{person: the tools the agent answers for them}, from LIVE_AGENT_PEOPLE (person ids, separated by spaces)"""
    return {p: SESSION_TOOLS for p in os.environ.get("LIVE_AGENT_PEOPLE", "").split()}


def start(core):
    people = []
    for raw in set(os.environ.get("LIVE_AGENT_PEOPLE", "").split()):
        person = str(uuid.UUID(raw))
        if person == core.seedkeys.OPERATOR:
            raise ValueError("personal account required")
        people.append(person)
        threading.Thread(target=Listener(core, person).poll, daemon=True).start()
        threading.Thread(target=Research(core, person).poll, daemon=True).start()
        threading.Thread(target=Dialogue(core, person).poll, daemon=True).start()

    if people:
        threading.Thread(target=task_pool, args=(core, people), daemon=True).start()
