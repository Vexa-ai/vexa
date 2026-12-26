from base import About
from pkg import View, at, each, facts, it, links, ui, view
from ..models.agent_job import AgentJob
from ..models.job_practice import JobPractice
from ..models.job_rule import JobRule


class JobPracticeView(View):
    on = JobPractice
    in_use = each(links(it, About, dir="in", kind=JobRule), key=str(at.id), name=str(at.body.text), sub=str(at.body.source_label), tone=str(at.body.state))
    changes = each(facts(it, "changed"), who=str(at.body.version), text=str(at.body.what), source=str(at.body.where), act=str(at.body.move))
    runs = each(links(it, About, dir="in", kind=AgentJob), key=str(at.id), name=str(at.body.title), sub=str(at.body.receipt),
                stage=str(at.body.stage), kind="AgentJob")
    page = ui.frame(title=it.job, meta=[{"value": it.version, "field": "version"}, {"value": it.role}], kids=[
        ui.section(title="Your rules", quiet="on", look="plain", kids=[
            ui.refs(items=view.in_use, look="cards", where="tone=in_use", empty="No rules yet: {brand} follows its default"),
            ui.refs(items=view.in_use, look="cards", where="tone=proposed", head="Proposed from your feedback: open one to keep or drop it", quiet="on")]),
        ui.section(title="How it works now", quiet="on", look="plain", fold="on", kids=[
            ui.text(value="Rules can't change these: {brand} keeps to what was said, never invents people or dates, and only you can change the rules."),
            ui.text(value=it.base)]),
        ui.section(title="What changed the default", quiet="on", look="plain", kids=[ui.thread(items=view.changes, empty="None", by="day")]),
        ui.section(title="Recent runs", quiet="on", look="plain", kids=[ui.refs(items=view.runs, empty="No runs yet")]),
    ])
