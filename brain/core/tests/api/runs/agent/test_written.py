"""A queue is read again only after a record of its kind was written: at once then, and once a minute whatever was named."""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.api.runs.agent import written
from core.api.runs.agent.chat import Dialogue
from core.api.runs.agent.live_notes import Listener
from core.api.runs.agent.research import Research
from core.api.runs.agent.tasks import task_pool


class Stop(BaseException):
    pass


class Changes:
    """the core's side: what was written, by id -> kind"""
    def __init__(self):
        self.told, self.listening, self.asked, self.broken = [], True, 0, False

    def subscribe(self, fn): self.told.append(fn)
    def up(self): return self.listening

    def kinds(self, person, ids):
        self.asked += 1
        if self.broken:
            raise OSError()
        return {i.split(":")[0] or None for i in ids}

    def write(self, *ids):
        for fn in self.told:
            fn(list(ids) if ids != (None,) else None)


class WrittenTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        clock = patch("core.api.runs.agent.written.time.monotonic", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.changes = Changes()
        self.written = written.Written(self.changes, "me")

    def quiet(self, *kinds):
        look = written.Look(self.written, *kinds)
        self.assertTrue(look.due())   # the first turn reads
        look.done()
        self.assertFalse(look.due())
        return look

    def test_a_record_without_a_kind(self):
        chat = self.quiet("ChatRequest")
        self.changes.write(":1", "Meeting:2")
        self.assertFalse(chat.due())

    def test_a_kind_it_waits_for(self):
        chat, jobs = self.quiet("ChatRequest"), self.quiet("AgentJob", "ModelProfile")
        self.changes.write("Meeting:1", "ChatRequest:2")
        self.assertEqual((jobs.due(), chat.due()), (False, True))   # whoever looks first asks for both
        self.assertEqual(self.changes.asked, 1)
        self.changes.write("ModelProfile:3")
        self.assertTrue(jobs.due())

    def test_what_is_written_while_it_reads(self):
        look = self.quiet("ChatRequest")
        self.changes.write("ChatRequest:1")
        self.assertTrue(look.due())
        self.changes.write("ChatRequest:2")
        look.done()
        self.assertTrue(look.due())

    def test_a_read_that_failed_is_made_again(self):
        look = self.quiet("ChatRequest")
        self.changes.listening = False
        self.assertTrue(look.due())
        self.changes.listening = True
        self.assertTrue(look.due())   # no done() between them

    def test_when_it_is_not_known(self):
        look = self.quiet("ChatRequest")
        self.changes.write(None)   # the listener missed some
        self.assertTrue(look.due())
        look.done()
        self.changes.write(*("Meeting:%d" % i for i in range(written.NAMED_MAX + 1)))   # too many to ask about
        self.assertTrue(look.due())
        look.done()
        self.changes.broken = True
        self.changes.write("Meeting:1")
        self.assertTrue(look.due())

    def test_once_in_a_while_whatever_was_named(self):
        look = self.quiet("ChatRequest")
        self.now += written.SLOW_S - 1
        self.assertFalse(look.due())
        self.now += 1
        self.assertTrue(look.due())

    def test_other_kinds_from_now_on(self):
        look = self.quiet("McpAction")
        look.due()
        look.done("McpAction", "Task")
        self.changes.write("Task:1")
        self.assertTrue(look.due())


class QueuesTest(unittest.TestCase):
    """Each queue at rest: the first turn finds nothing, and the turns after it ask the brain nothing until its kind is written."""
    def core(self, found):
        def call_tool(person, tool, args, session):
            self.assertEqual(tool, "find")
            self.finds.append(args["kind"])
            return {"results": found.get(args["kind"], [])}
        self.finds, self.changes = [], Changes()
        return SimpleNamespace(
            AGENT=SimpleNamespace(session=None), mcpauth=SimpleNamespace(AGENT="agent"), take_thread_state=lambda state: None,
            not_ended=lambda person: None, core_setting=lambda key: True, mcp=SimpleNamespace(call_tool=call_tool), changes=self.changes)

    def turns(self, module, poll, writes):
        """what each turn asked; writes: what is written after each"""
        seen, left = [], list(writes)
        def sleep(seconds):
            seen.append(self.finds[:])
            self.finds.clear()
            if not left:
                raise Stop()
            write = left.pop(0)
            if write:
                self.changes.write(write)
        with patch("core.api.runs.agent.%s.time.sleep" % module, sleep), self.assertRaises(Stop):
            poll()
        return seen

    def test_each(self):
        for module, queue, kind, asks in (("chat", Dialogue, "ChatRequest", ["ChatRequest"]), ("research", Research, "AgentJob", ["AgentJob"]),
                                          ("live_notes", Listener, "ModelProfile", ["ModelProfile"])):
            with self.subTest(module):
                core = self.core({})
                poll = lambda: queue(core, "me").poll(written.Written(self.changes, "me"))   # noqa: B023  called in this round
                self.assertEqual(self.turns(module, poll, [None, "Meeting:1", kind + ":2", None]), [asks, [], [], asks, []])

    def test_tasks(self):
        class Now:   # a pool that does the work where it is asked for
            def __init__(self, **kw): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def submit(self, fn, *args):
                fn(*args)
                return SimpleNamespace(done=lambda: True, exception=lambda: None)
        core = self.core({})
        with patch("core.api.runs.agent.tasks.ThreadPoolExecutor", Now):
            seen = self.turns("tasks", lambda: task_pool(core, {"me": written.Written(self.changes, "me")}), [None, "McpAction:1", "Meeting:2"])
        self.assertEqual(seen, [["McpAction"], [], ["McpAction"], []])


if __name__ == "__main__":
    unittest.main()
