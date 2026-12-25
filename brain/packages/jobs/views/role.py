from base import About
from pkg import View, at, each, it, links, ui, view
from ..models.agent_job import AgentJob
from ..models.role import Role


class RoleView(View):
    on = Role
    jobs = each(links(it, About, dir="in", kind=AgentJob), stage=str(at.body.stage), beat=str(at.body.beat), said=str(at.body.said),
                summary=str(at.body.summary), ref=str(at.body.ref), intent=str(at.body.intent), title=str(at.body.title))   # its watch jobs: who works now
    page = ui.frame(eyebrow="Agent role", title=it.name, kids=[
        ui.section(title="Agent", look="bare", kids=[ui.live(jobs=view.jobs, intent="watch", look="watch", says=[{"value": "updating", "text": "Agent watching", "mark": "on"}, {"value": "stopped", "text": "Agent stopped, last heard {t}", "press": "again", "label": "Resume"}, {"value": "stopped", "text": "Agent stopped", "press": "again", "label": "Resume"}, {"value": "none|waiting|done|failed", "text": "No agent watching", "press": "ask", "label": "Ask agent to watch"}])]),
        ui.text(value="To start it: open a new session in Claude, or another agent connected to Vexa, and paste the copied line. Nothing else is needed. It works while that session is open."),
        ui.text(value=it.about),
        ui.kv(rows=[{"label": "Needs", "value": it.needs}, {"label": "Who can start it", "value": it.audience}]),
        ui.section(title="Takes jobs for", quiet="on", look="plain", kids=[ui.list(items=it.consumes, look="bullets")]),
        ui.section(title="Reads first", quiet="on", look="plain", fold="on", kids=[ui.text(value=it.bootstrap)]),
    ])
