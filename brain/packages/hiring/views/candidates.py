"""The Candidates list, a candidate's page, and the Candidates box on the home page."""
from pkg import Entry, HomeBox, View, at, each, it, links, ui, view

from ..models.candidate import Candidate


class CandidatesEntry(Entry):
    """The sidebar lists candidates, by interview time, candidates with none planned first, with a bar of how many are in each stage."""
    under = "crm"
    label = "Candidates"
    rank = 50
    kind = Candidate
    icon = "person"
    order = "next_interview_at"
    columns = ["name", "role", "stage", "next_interview_at", "source"]
    view = {"headers": {"next_interview_at": "Next interview"},
            "labels": {"stage": {"applied": "Applied", "screen": "Screen", "interview": "Interview", "offer": "Offer",
                                 "hired": "Hired", "declined": "Declined"}},
            "bar": "stage"}


class CandidateView(View):
    on = Candidate
    people = each(links(it, Candidate.person), key=at.id, name=at.body.name, sub=at.body.title)
    page = ui.frame(eyebrow=it.stage, title=it.name, kids=[
        ui.kv(rows=[{"label": "Role", "value": it.role}, {"label": "Next interview", "value": it.next_interview_at},
                    {"label": "Source", "value": it.source}]),
        ui.section(title="Person", kids=[ui.refs(items=view.people, empty="Nobody linked yet")]),
    ])


class Candidates(HomeBox):
    """The interviews to come on the home page: how many candidates in process have one planned, in which stage, and the next ones."""
    title = "Next interviews"
    kind = Candidate
    where = {"all": [{"path": "record.stage", "op": "ne", "value": "hired"},
                     {"path": "record.stage", "op": "ne", "value": "declined"},
                     {"path": "record.next_interview_at", "op": "future"}]}
    number = "count"
    split = "stage"
    rows = {"lim": 3, "order": "next_interview_at", "right": ["next_interview_at", "role"]}
    rank = 80
