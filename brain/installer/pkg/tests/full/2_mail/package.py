"""Mail · messages people sent, read with each person's own grant, and the job that sorts them."""
from pkg import (Automation, Collection, Connection, Entry, Field, Flow, Move, Node, Package, Stage, Tool, View, arg, change_on, copy, do,
                 it, record, ui)
from base import Named, TheGroup


class InboundFlow(Flow):
    """A message from new to answered."""
    new = Stage("active", start=True)
    answered = Stage("final")
    answer = Move(frm="new", to="answered", who=TheGroup)


class Inbound(Named):
    """Someone wrote to the group."""
    kind_of = Field(values=["question", "request"], required=True)
    worth = Field(max=40)
    reply = Field(max=2000)
    flow = InboundFlow


class SortRun(Node):
    """One run of the sorting job."""
    run_key = Field(max=64, required=True)
    state = Field(max=20)

    class Meta:
        strict = True


class Mailbox(Connection):
    """A person's own mailbox."""
    name = "example-mailbox"
    host = "mail.example.com"
    auth = "person"
    sign_in = {"signed_in": {"field": "email_verified", "value": "true"}}
    calls = {"messages.list": {"method": "GET", "path": "/messages", "args": [], "money": False}}
    interval = 86400


class MailRecords(Collection):
    """Where the package keeps its jobs."""


class SortWhenAsked(Automation):
    """a run asked for starts one job"""
    scope = MailRecords
    trigger = change_on(kind="SortRun", field="state")
    when = [record.state == "asked"]
    steps = [do.create(in_=MailRecords, key=copy(record.run_key),
                       body={"kind": "AgentJob", "title": "Sort my inbox", "role": "any", "stage": "waiting", "how": "Sort each message."})]
    interval = 86400


class InboundEntry(Entry):
    label = "Inbound"
    kind = Inbound
    icon = "question"
    view = {"blanks": {"reply": "needs_you"}, "hide": {"field": "worth", "among": ["none"]}}


class InboundView(View):
    on = Inbound
    page = ui.frame(title=it.name, kids=[ui.kv(rows=[{"label": "Reply", "value": it.reply}])])


class AddInbound(Tool):
    """File a message someone sent."""
    name = Field(max=160, required=True)
    kind_of = Field(values=["question", "request"], required=True)
    steps = [do.create(as_="inbound", body={"kind": "Inbound", "name": arg.name, "kind_of": arg.kind_of, "stage": "new"})]


package = Package("Mail", "1.0.0", uses={"Base": "^1.1", "Shell": "^2.1", "Jobs": "^1.0"})
