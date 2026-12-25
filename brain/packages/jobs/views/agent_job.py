from pkg import View, at, each, facts, it, ui, view
from ..models.agent_job import AgentJob


class AgentJobView(View):
    on = AgentJob
    history = each(facts(it, "moved"), who=str(at.at), text=str(at.body.why), source=str(at.body.to))
    page = ui.frame(eyebrow=it.stage, title=it.title, kids=[
        ui.kv(rows=[{"label": "Role", "value": it.role}, {"label": "About", "value": it.about}, {"label": "Waits for", "value": it.needs}, {"label": "Next", "value": it.next},
                    {"label": "Taken by", "value": it.consumer_kind}, {"label": "Session or run", "value": it.consumer_ref},
                    {"label": "Practice", "value": it.receipt}]),
        ui.section(title="Rules followed", quiet="on", look="plain", kids=[ui.list(items=it.followed, look="bullets")]),
        ui.section(title="How", kids=[ui.thread(items=[{"who": "How", "text": it.how}])]),
        ui.section(title="History", kids=[ui.thread(items=view.history, empty="None", by="day")]),
    ])
