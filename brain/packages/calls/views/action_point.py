from pkg import View, at, each, facts, it, links, ui, view
from ..models.action_point import ActionPoint


class ActionPointView(View):
    on = ActionPoint
    owners = each(links(it, ActionPoint.owner), key=str(at.id), name=str(at.body.name))
    calls = each(links(it, ActionPoint.meeting), key=str(at.id), name=str(at.body.title))
    history = each(facts(it, "moved"), who=str(at.at), text=str(at.body.to), source=str(at.source))
    page = ui.frame(title=it.title, kids=[
        ui.moves(kind="ActionPoint", stage=it.stage, labels="accept=Accept|dismiss=Dismiss|wait=Waiting on them|resume=Back to do"),
        ui.kv(dense="on", rows=[{"label": "Stage", "value": it.stage, "field": "stage"}, {"label": "Owner", "value": view.owners["/0/key"]}, {"label": "As heard", "value": it.owner_name}, {"label": "Due", "value": it.due},
                                {"label": "Meeting", "value": view.calls["/0/key"], "at": it.said_at}]),
        ui.section(title="Said in the call", quiet="on", look="plain", kids=[ui.text(value=it.quote, look="quote")]),
        ui.section(title="History", quiet="on", kids=[   # a story, oldest first: suggested by the agent from the call, then each move
            ui.thread(items=view.history, empty="None", by="day", field="stage", sources="Shell=You|=Agent", order="oldest",
                      first_text="suggested", first_made=it.id, first_source="tool", first_src=view.calls["/0/key"], first_at=it.said_at)]),
    ])
