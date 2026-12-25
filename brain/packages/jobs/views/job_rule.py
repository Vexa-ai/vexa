from pkg import View, at, each, facts, it, ui, view
from ..models.job_rule import JobRule


class JobRuleView(View):
    on = JobRule
    history = each(facts(it, "changed"), who=str(at.body.where), text=str(at.body.what), act=str(at.body.why))
    page = ui.frame(eyebrow=it.state, title=it.text, meta=[{"value": it.source_label}], kids=[
        ui.rulepress(label="Keep", stale="Changed since you opened it: reload", value="in_use", current=it.state, only="proposed", move="kept", text=it.text),
        ui.rulepress(label="Drop", stale="Changed since you opened it: reload", value="off", current=it.state, only="proposed", move="dropped", text=it.text),
        ui.rulepress(label="Turn off", stale="Changed since you opened it: reload", value="off", current=it.state, only="in_use", move="off", text=it.text),
        ui.rulepress(label="Turn back on", stale="Changed since you opened it: reload", value="in_use", current=it.state, only="off", move="on", text=it.text),
        ui.kv(dense="on", rows=[{"label": "Why", "value": it.why}, {"label": "From", "value": it.origin}]),
        ui.section(title="History", quiet="on", kids=[ui.thread(items=view.history, empty="None", by="day")]),
    ])
