from base import About, Attended, HiresUsFor, InIndustry, Leads, Publishes, WorksAt
from jobs import AgentJob
from people import Company, Industry, Person, PublicPage, UserJob
from pkg import View, at, connection, each, facts, it, links, older, row, ui, view
from ..models.action_point import ActionPoint
from ..models.brief import Brief
from ..models.meeting import Meeting
from ..models.topic import Topic
from ..models.transcript import Transcript


class MeetingView(View):
    on = Meeting
    people = each(links(it, Attended, dir="in", kind=Person), key=str(at.id), name=str(at.body.name), sub=str(at.body.title), sort="person", email=str(at.body.email))
    notes = each(facts(it, "note", "learned"), who=str(at.body.at), text=str(at.body.text), source=str(at.source))
    summary = each(facts(it, "summary"), who=str(at.at), text=str(at.body.text))
    ended_long = older(it.ended_at, 600)   # the call's bar: ended over ten minutes ago (no_words, not left)
    exchange = each(facts(it, "exchange"), who=str(at.body.who), act=str(at.body.act), text=str(at.body.text), at=str(at.body.said_at))
    hides = each(facts(it, "hidden", "shown"), key=str(at.body.of), what=str(at.body.kind))   # turns said again, better (hide_turn): not drawn
    topics = each(links(it, About, dir="in", kind=Topic), key=str(at.id), name=str(at.body.name), sub=str(at.body.sort),
                  sort=str(at.body.sort), tone=str(at.body.state))
    companies = each(links(it, About, dir="in", kind=Company), key=str(at.id), name=str(at.body.name), sub=str(at.body.domain), sort="company",
                     needs=each(links(at, HiresUsFor, dir="out", kind=UserJob), name=str(at.body.name)),
                     industry=each(links(at, InIndustry, dir="out", kind=Industry), key=str(at.id), name=str(at.body.name)),
                     leadership=each(links(at, Leads, dir="in", kind=Person), key=str(at.id), name=str(at.body.name), sub=str(at.body.title)),
                     shape="square", sites=each(links(at, Publishes, dir="out", kind=PublicPage), where=at.body.category == "website", url=str(at.body.url)),
                     team=each(links(at, WorksAt, dir="in", kind=Person), key=str(at.id), name=str(at.body.name)))
    next = each(facts(it, "next_step"), text=str(at.body.text))   # the call's own next step, under its recap
    # Page research has its own status and findings in Shell. It can run during a brief or recap.
    jobs = each(links(it, About, dir="in", kind=AgentJob), where=at.body.role != "web_research",
                stage=str(at.body.stage), beat=str(at.body.beat), said=str(at.body.said),
                summary=str(at.body.summary), ref=str(at.body.ref), intent=str(at.body.intent), title=str(at.body.title))
    # A pasted ref and the automatic meeting job can run at the same time.
    local_jobs = each(links(it, About, dir="in", kind=AgentJob), where=at.body.role == "any",
                      stage=str(at.body.stage), beat=str(at.body.beat), said=str(at.body.said), intent=str(at.body.intent))
    meeting_jobs = each(links(it, About, dir="in", kind=AgentJob), where=at.body.role == "meetings",
                        stage=str(at.body.stage), beat=str(at.body.beat), said=str(at.body.said), intent=str(at.body.intent))
    actions = each(links(it, Meeting.actions), key=str(at.id), name=str(at.body.title), sub=str(at.body.owner_name), kind=str(at.body.kind), stage=str(at.body.stage), at=str(at.body.said_at))
    # the planned call a bot record is the same as (same_call): its brief, shown under the bot record's Prep
    plan = each(links(it, About, dir="out", kind=Meeting), key=str(at.id), name=str(at.body.title), prep=str(at.body.prep))
    # its brief: the Brief About it, which only the person reads; a member of a space it is shared in reads none
    brief = each(links(it, About, dir="in", kind=Brief), key=str(at.id), goal=str(at.body.goal), agenda=at.body.agenda, watch_out=at.body.watch_out, questions=at.body.questions,
                 company=str(at.body.company), job=str(at.body.job), industry=str(at.body.industry), headcount=str(at.body.headcount), headcount_note=str(at.body.headcount_note), funding=str(at.body.funding),
                 leadership=at.body.leadership, people=at.body.people)
    # its prep jobs, the person's own as the brief is: the goal they asked with, shown until the brief says it
    preps = each(links(it, About, dir="in", kind=AgentJob), where=at.body.title == "Prep this call", wanted=str(at.body.wanted))
    words = each(links(it, About, dir="in", kind=Transcript), key=str(at.id), vexa_id=str(at.body.vexa_id), platform=str(at.body.platform),
                 native_meeting_id=str(at.body.native_meeting_id), status=str(it.body.status), title=str(it.body.title))
    # by_id: this sitting's words, never the newest sitting on a reused link; live stays on the link, the sitting now on
    lines = connection("vexa-meetings", "transcript.by_id", node=row.key, pick="words", live="transcript.live",
                       args={"meeting_id": row.vexa_id},
                       each="/segments", shape={"who": "/speaker", "start": "/start", "end": "/end", "text": "/text",
                                                       "id": "/segment_id", "done": "/completed"})
    # the recording's first audio file, for the drawer's player: its bytes come through recording.media, bound to the Transcript
    rec = connection("vexa-meetings", "transcript.by_id", node=row.key, pick="words",
                     args={"meeting_id": row.vexa_id},
                     each="/data/recordings", shape={"media": "/media_files/0/id", "origin": "/media_files/0/capture_started_at_ms"})
    # the page: the name, then one line (when, how long, where), then the call, the transcript beside it
    page = ui.frame(title=[it.title, view.plan["/0/name"]], alt=it.native_meeting_id, state=[it.completion_reason, it.status], solo="on", ahead=it.started_at, passed="Not recorded", passed_from="scheduled",
                    meta=[{"value": it.named_by, "field": "named_by"}, {"value": it.started_at}, {"value": it.duration_seconds, "as": "clock"}, {"value": it.ended_at, "from": it.started_at, "as": "span"},
                          {"value": it.platform, "field": "platform"}], kids=[   # the platform only: its code is noise
        # the open agent job's strip, under the page bar. After the call: until the recap is written, and not when nothing was
        # recorded (no recap will come). Before the call: only while the brief is being written. While the call runs the Listening
        # row says it once, so no strip
        ui.section(title="Agent", look="bare", kids=[
            ui.section(title="Agent", look="bare", unless=view.summary, when=it.status, among="stopping|completed|failed", kids=[
                ui.section(title="", look="bare", when=it.transcription_outcome, but="no_output", kids=[
                    ui.section(title="", look="bare", when=it.bot_outcome, but="never_admitted", kids=[ui.live(jobs=view.jobs, skip="listen|watch", says=[{"value": "waiting", "text": "{title} \u00b7 Waiting for your agent"}, {"value": "waiting", "text": "Waiting for your agent"},
                    {"value": "updating", "text": "{title} \u00b7 Updating: {said}", "mark": "on"}, {"value": "updating", "text": "Updating: {said}", "mark": "on"},
                    {"value": "stopped", "text": "{title} \u00b7 Agent stopped", "press": "again", "label": "Resume"}, {"value": "stopped", "text": "Agent stopped", "press": "again", "label": "Resume"},
                    {"value": "done", "text": "{title} \u00b7 {summary}"}, {"value": "done", "text": "{summary}"},
                    {"value": "failed", "text": "{title} \u00b7 Agent couldn\u2019t finish", "press": "again", "label": "Retry"}, {"value": "failed", "text": "Agent couldn\u2019t finish", "press": "again", "label": "Retry"}])])])]),
            ui.section(title="Brief", look="bare", when=it.status, among="scheduled", kids=[
                ui.section(title="Brief", look="bare", when=it.prep, among="asked", kids=[ui.live(jobs=view.jobs, skip="listen|watch", says=[{"value": "none", "text": "Brief requested"},
                    {"value": "waiting", "text": "{title} \u00b7 Waiting for your agent"}, {"value": "waiting", "text": "Waiting for your agent"},
                    {"value": "updating", "text": "{title} \u00b7 Updating: {said}", "mark": "on"}, {"value": "updating", "text": "Updating: {said}", "mark": "on"},
                    {"value": "updating", "text": "Preparing the brief", "mark": "on"},
                    {"value": "stopped", "text": "{title} \u00b7 Agent stopped", "press": "again", "label": "Resume"}, {"value": "stopped", "text": "Agent stopped", "press": "again", "label": "Resume"},
                    {"value": "done", "text": "{title} \u00b7 {summary}"}, {"value": "done", "text": "{summary}"},
                    {"value": "failed", "text": "{title} \u00b7 Agent couldn\u2019t finish", "press": "again", "label": "Retry"}, {"value": "failed", "text": "Agent couldn\u2019t finish", "press": "again", "label": "Retry"}])])])]),
        ui.section(title="Listening", look="bare", when=it.status, among="requested|joining|awaiting_admission|active", kids=[
            ui.live(jobs=view.local_jobs, intent="listen", look="listen", target=it.id,
                    says=[{"value": "updating", "text": "Local MCP · {said}", "mark": "on"},
                          {"value": "updating", "text": "Local MCP · Listening", "mark": "on"},
                          {"value": "stopped|failed", "text": "Local MCP · Stopped", "press": "again", "label": "Resume"},
                          {"value": "waiting", "text": "Local MCP · Waiting for agent", "press": "ask", "label": "Copy again"},
                          {"value": "none|done", "text": "Local MCP", "press": "ask", "label": "Copy listening request"}]),
            # The automatic job can also be claimed by an MCP session. Show the
            # actual worker's report, never infer a cloud connection from a job.
            ui.live(jobs=view.meeting_jobs, intent="listen", look="listen", target=it.id,
                    says=[{"value": "updating", "text": "{said}", "mark": "on"},
                          {"value": "updating", "text": "Meeting agent · Connected", "mark": "on"},
                          {"value": "stopped|failed", "text": "Meeting agent · Stopped"},
                          {"value": "waiting", "text": "Waiting for a listener"},
                          {"value": "none|done", "text": "No active listener reported"}])]),
        # Permission is independent of the listener job. Show it before the call
        # and while joining/live, without changing when either job may start.
        ui.section(title="Cloud notes", look="bare", when=it.status, among="scheduled|requested|joining|awaiting_admission|active", kids=[
            ui.modelaccess(role="meetings", purpose="live_notes", title="Cloud notes",
                checking="Checking access…", unavailable="Couldn’t verify access", missing="Choose a personal Meetings or Default model",
                disabled="Allow live notes and set a budget", enabled="Permission enabled",
                settings="Personal connection settings", profiles="Models", refresh="Check again",
                notice="On eligible calls, the selected model receives new and corrected transcript text, including earlier lines when it connects. Your personal API account pays for input and output tokens from your shared monthly budget.",
                timing="Allow live notes before the call starts. Changing permission won’t start or restart an existing listening job.",
                rates=[])]),   # {"model", "text"} rows: the price shown beside a model; none is shipped
        # a planned call's bar (scheduled, no_show): the Shell's planBar draws its plan words; the bot sent for it is keyed as data (keys), each state in Calls' words (kids)
        ui.section(title="", look="bare", when=it.status, among="scheduled|no_show", kids=[
            ui.statebar(state=it.status, connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                       done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                       args=[{"name": "platform", "value": it.platform, "field": "platform"}, {"name": "native_meeting_id", "value": it.native_meeting_id, "field": "native_meeting_id"}],
                       # whether the bot will join, as data: the record its watch field names, read as the caller, then the first joins
                       # row whose where holds. The call's own switch says yes or no; with none written nobody can tell
                       follow="watch",
                       planned=it.calendar_event, switch="bots_join",
                       joins=[{"key": "off", "where": "{\"all\":[{\"path\":\"record.bots_join\",\"op\":\"eq\",\"value\":\"off\"}]}"},
                              {"key": "not_planned", "where": "{\"any\":[{\"path\":\"record.calendar_event\",\"op\":\"missing\"},{\"path\":\"watch\",\"op\":\"missing\"},{\"path\":\"watch.state\",\"op\":\"ne\",\"value\":\"active\"}]}"},
                              {"key": "yes", "where": "{\"all\":[{\"path\":\"record.bots_join\",\"op\":\"eq\",\"value\":\"on\"}]}"},
                              {"key": "unknown", "where": "{}"}],
                       # the bot sent for this plan, read as data: the first row its record matches names the state drawn
                       keys=[{"field": "status", "value": "stopping", "key": "leaving"},
                             {"field": "status", "value": "active", "key": "live"},
                             {"field": "status", "value": "requested|joining", "key": "joining"},
                             {"field": "status", "value": "awaiting_admission", "key": "admit"},
                             {"field": "completion_reason", "value": "platform_join_refused", "key": "refused"},
                             {"field": "completion_reason", "value": "awaiting_admission_rejected", "key": "shut_rejected"},
                             {"field": "completion_reason", "value": "awaiting_admission_timeout", "key": "shut"},
                             {"field": "status", "value": "failed", "key": "failed"},
                             {"field": "transcription_outcome", "value": "no_output", "key": "left_silent", "within": "600", "from": "ended_at"},
                             {"field": "transcription_outcome", "value": "no_output", "key": "no_words"},
                             {"field": "status", "value": "completed", "key": "left", "within": "600", "from": "ended_at"},
                             {"field": "status", "value": "completed", "key": "over"}],
                       fields=[{"prop": "since", "field": "started_at"}, {"prop": "asked", "field": "status_at"}, {"prop": "ended", "field": "ended_at"}],
                       kids=[
                    ui.state(key="live", tag="Live", tag_when="live", one="{t} elapsed", role="timer", more="{sub}", look="quiet", phase="in", verb="ask", word="remove"),
                    ui.state(key="sure", tag="Live", tag_when="live", one="{t} elapsed", role="timer", more="Remove {brand} from this call? The transcript stops here.", look="sure", keep_shown="on", phase="in", verb="stop", word="remove"),
                    ui.state(key="leaving", tag="Live", tag_when="live", one="{brand} is leaving the call\u2026", off="on", phase="in"),
                    ui.state(key="gone", tag="Live", tag_when="live", one="{brand} is still in the call.", more="Removing it didn\u2019t work.", look="black", phase="in", verb="stop", word="try_again"),
                    ui.state(key="joining", one="{brand} is joining", off="busy", steps=[{"word": "Scheduled"}, {"word": "Sent"}, {"word": "Let in"}, {"word": "Recording"}], at="1", phase="waiting", verb="stop", word="cancel"),
                    ui.state(key="admit", one="In your call, press Admit.", more="Waiting {asked}", off="busy", steps=[{"word": "Scheduled"}, {"word": "Sent"}, {"word": "Let in"}, {"word": "Recording"}], at="2", hint="Not the host? Ask them to admit {brand}. You can leave this page; the call stays in Meetings.", phase="waiting", verb="stop", word="cancel"),
                    ui.state(key="refused", one="The platform refused {brand}", more="Nobody in the call was asked to let it in. Nothing was recorded.", off="busy", look="black", refused_more="Refused", phase="ended", verb="start", word="ask_again"),
                    ui.state(key="shut_rejected", one="{brand} wasn\u2019t let in", more="Someone in the call turned it away. Nothing was recorded.", off="busy", look="black", refused_more="Refused", phase="ended", verb="start", word="ask_again"),
                    ui.state(key="shut", one="{brand} wasn\u2019t let in", more="Nobody admitted it, so it left. Nothing was recorded.", off="busy", look="black", refused_more="Refused", phase="ended", verb="start", word="ask_again"),
                    ui.state(key="failed", one="{brand} did not get into this call.", phase="ended"),
                    ui.state(key="left_silent", tag="Ended", one="{brand} left the call.", more="It heard no speech, so there are no notes.", off="busy", busy_quiet="on", phase="ended", verb="start", word="send_back"),
                    ui.state(key="no_words", one="{brand} was in this call and heard no speech.", phase="ended"),
                    ui.state(key="left", tag="Ended", one="{brand} left the call.", more="The transcript is here. A recap comes from your own agent, once one is connected.", off="busy", busy_quiet="on", phase="ended", verb="start", word="send_back"),
                    ui.state(key="over", one="{brand} was in this call.", phase="ended"),
                    # the plan's own states, before a bot is sent; {t} the engine's time
                    ui.state(key="will", one="{brand} will join at {t}", more="Not sent yet. It has the link from the invite and goes in about a minute before the start.", busy_more="Asking…", steps=[{"word": "Scheduled"}, {"word": "Sent"}, {"word": "Let in"}, {"word": "Recording"}], at="0", act_send="Send {brand} now", act_off="Don’t send"),
                    ui.state(key="will_day", one="{brand} will join on {t}", more="Not sent yet. It has the link from the invite and goes in about a minute before the start.", busy_more="Asking…", steps=[{"word": "Scheduled"}, {"word": "Sent"}, {"word": "Let in"}, {"word": "Recording"}], at="0", act_send="Send {brand} now", act_off="Don’t send"),
                    ui.state(key="off", one="{brand} won’t join this call", more="You turned it off for this call. Your other calls are not affected.", busy_more="Asking…", main="on", act_on="Send it to this call", act_send="Send {brand} now"),
                    ui.state(key="account_off", one="{brand} won’t join this call", more="Joining calls is off for this calendar.", busy_more="Asking…", main="on", act_on="Send it to this call", act_send="Send {brand} now"),
                    ui.state(key="no_link", one="{brand} can’t join: no call link", more="The invite has no {platforms} link. Paste one when the call starts.", busy_more="Asking…", paste="The call’s {platforms} link", paste_go="Send {brand} now", paste_bad="That isn’t a meeting link", main="on", act_paste="Paste a link"),
                    ui.state(key="late", one="{brand} is not in this call", more="The call’s time has come and no bot was sent.", busy_more="Asking…", main="on", act_send="Send {brand} now"),
                    ui.state(key="by_hand", one="{brand} won’t join by itself", more="No connected calendar sends it to this call. You can send it when the call starts.", busy_more="Asking…", main="on", act_send="Send {brand} now"),
                    ui.state(key="unknown", one="We can’t tell if {brand} will join", more="Its calendar’s settings could not be read.", busy_more="Asking…", main="on", act_send="Send {brand} now")])]),
        # the call's one bar, keyed: each state's own bar, picked by the sections that hold it, in Calls' words
        ui.section(title="", look="bare", when=it.status, among="active", kids=[
            ui.statebar(state=it.status, key="live", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                ui.state(key="live", tag="Live", tag_when="live", one="{t} elapsed", role="timer", more="{sub}", look="quiet", phase="in", verb="ask", word="remove"),
                ui.state(key="sure", tag="Live", tag_when="live", one="{t} elapsed", role="timer", more="Remove {brand} from this call? The transcript stops here.", look="sure", keep_shown="on", phase="in", verb="stop", word="remove"),
                ui.state(key="leaving", tag="Live", tag_when="live", one="{brand} is leaving the call\u2026", off="on", phase="in"),
                ui.state(key="gone", tag="Live", tag_when="live", one="{brand} is still in the call.", more="Removing it didn\u2019t work.", look="black", phase="in", verb="stop", word="try_again")])]),
        # stopping is its own key, leaving
        ui.section(title="", look="bare", when=it.status, among="stopping", kids=[
            ui.statebar(state=it.status, key="leaving", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                ui.state(key="live", tag="Live", tag_when="live", one="{t} elapsed", role="timer", more="{sub}", look="quiet", phase="in", verb="ask", word="remove"),
                ui.state(key="sure", tag="Live", tag_when="live", one="{t} elapsed", role="timer", more="Remove {brand} from this call? The transcript stops here.", look="sure", keep_shown="on", phase="in", verb="stop", word="remove"),
                ui.state(key="leaving", tag="Live", tag_when="live", one="{brand} is leaving the call\u2026", off="on", phase="in"),
                ui.state(key="gone", tag="Live", tag_when="live", one="{brand} is still in the call.", more="Removing it didn\u2019t work.", look="black", phase="in", verb="stop", word="try_again")])]),
        ui.section(title="", look="bare", when=it.status, among="requested|joining", kids=[
            ui.statebar(state=it.status, key="joining", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                ui.state(key="joining", one="{brand} is joining", off="busy", steps=[{"word": "Scheduled"}, {"word": "Sent"}, {"word": "Let in"}, {"word": "Recording"}], at="1", phase="waiting", verb="stop", word="cancel"),
                ui.state(key="sure", tag="Live", tag_when="live", one="{t} elapsed", role="timer", more="Remove {brand} from this call? The transcript stops here.", look="sure", keep_shown="on", phase="in", verb="stop", word="remove"),
                ui.state(key="leaving", tag="Live", tag_when="live", one="{brand} is leaving the call\u2026", off="on", phase="in"),
                ui.state(key="gone", tag="Live", tag_when="live", one="{brand} is still in the call.", more="Removing it didn\u2019t work.", look="black", phase="in", verb="stop", word="try_again")])]),
        ui.section(title="", look="bare", when=it.status, among="awaiting_admission", kids=[
            ui.statebar(state=it.status, key="admit", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                ui.state(key="admit", one="In your call, press Admit.", more="Waiting {asked}", off="busy", steps=[{"word": "Scheduled"}, {"word": "Sent"}, {"word": "Let in"}, {"word": "Recording"}], at="2", hint="Not the host? Ask them to admit {brand}. You can leave this page; the call stays in Meetings.", phase="waiting", verb="stop", word="cancel"),
                ui.state(key="sure", tag="Live", tag_when="live", one="{t} elapsed", role="timer", more="Remove {brand} from this call? The transcript stops here.", look="sure", keep_shown="on", phase="in", verb="stop", word="remove"),
                ui.state(key="leaving", tag="Live", tag_when="live", one="{brand} is leaving the call\u2026", off="on", phase="in"),
                ui.state(key="gone", tag="Live", tag_when="live", one="{brand} is still in the call.", more="Removing it didn\u2019t work.", look="black", phase="in", verb="stop", word="try_again")])]),
        ui.section(title="", look="bare", when=it.status, among="completed", unless=view.summary, kids=[
            ui.section(title="", look="bare", unless=view.ended_long, kids=[
                ui.section(title="", look="bare", when=it.completion_reason, but="stopped", kids=[
                ui.section(title="", look="bare", when=it.transcription_outcome, but="no_output", kids=[
                    ui.statebar(state=it.status, key="left", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                        done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                        args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                        ui.state(key="left", tag="Ended", one="{brand} left the call.", more="The transcript is here. A recap comes from your own agent, once one is connected.", off="busy", busy_quiet="on", phase="ended", verb="start", word="send_back")])]),
                ui.section(title="", look="bare", when=it.transcription_outcome, among="no_output", kids=[
                    ui.statebar(state=it.status, key="left_silent", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                        done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                        args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                        ui.state(key="left_silent", tag="Ended", one="{brand} left the call.", more="It heard no speech, so there are no notes.", off="busy", busy_quiet="on", phase="ended", verb="start", word="send_back")])])]),
                ui.section(title="", look="bare", when=it.completion_reason, among="stopped", kids=[   # a stopped call where nothing was heard reads no_words, not stopped_in
                ui.section(title="", look="bare", when=it.transcription_outcome, but="no_output", kids=[
                    ui.statebar(state=it.status, key="stopped_in", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                        done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                        args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                        ui.state(key="stopped_in", tag="Stopped", one="You took {brand} out.", more="The transcript up to then is in the player at the bottom.", off="busy", busy_quiet="on", phase="ended", verb="start", word="send_back")])]),
                ui.section(title="", look="bare", when=it.transcription_outcome, among="no_output", kids=[
                    ui.statebar(state=it.status, key="no_words", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                        done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                        args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                        ui.state(key="no_words", one="{brand} was in this call and heard no speech.", phase="ended")])])])]),
            ui.section(title="", look="bare", when=view.ended_long, among="true", kids=[
                ui.section(title="", look="bare", when=it.transcription_outcome, among="no_output", kids=[
                    ui.statebar(state=it.status, key="no_words", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                        done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                        args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                        ui.state(key="no_words", one="{brand} was in this call and heard no speech.", phase="ended")])])])]),
        ui.section(title="", look="bare", when=it.status, among="failed", kids=[
            ui.section(title="", look="bare", when=it.completion_reason, among="platform_join_refused", kids=[
                ui.statebar(state=it.status, key="refused", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                    done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                    args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                    ui.state(key="refused", one="The platform refused {brand}", more="Nobody in the call was asked to let it in. Nothing was recorded.", off="busy", look="black", refused_more="Refused", phase="ended", verb="start", word="ask_again")])]),
            ui.section(title="", look="bare", when=it.completion_reason, among="awaiting_admission_rejected", kids=[
                ui.statebar(state=it.status, key="shut_rejected", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                    done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                    args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                    ui.state(key="shut_rejected", one="{brand} wasn\u2019t let in", more="Someone in the call turned it away. Nothing was recorded.", off="busy", look="black", refused_more="Refused", phase="ended", verb="start", word="ask_again")])]),
            ui.section(title="", look="bare", when=it.completion_reason, among="awaiting_admission_timeout", kids=[
                ui.statebar(state=it.status, key="shut", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                    done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                    args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                    ui.state(key="shut", one="{brand} wasn\u2019t let in", more="Nobody admitted it, so it left. Nothing was recorded.", off="busy", look="black", refused_more="Refused", phase="ended", verb="start", word="ask_again")])]),
            ui.section(title="", look="bare", when=it.completion_reason, among="stopped", kids=[
                ui.section(title="", look="bare", when=it.bot_outcome, among="never_admitted", kids=[
                    ui.statebar(state=it.status, key="stopped_out", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                        done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                        args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                        ui.state(key="stopped_out", tag="Stopped", one="You took {brand} out before it got in.", more="Nothing was recorded.", phase="ended")])]),
                ui.section(title="", look="bare", when=it.bot_outcome, but="never_admitted", kids=[
                    ui.statebar(state=it.status, key="stopped_in", connection="vexa-meetings", stop="bot.stop", start="bot.start", since=it.started_at, asked=it.status_at, ended=it.ended_at,
                        done=view.summary, url=it.meeting_url, sub=it.platform, reason=it.completion_reason, shut="awaiting_admission_rejected|awaiting_admission_timeout",
                        args=[{"name": "platform", "value": it.platform}, {"name": "native_meeting_id", "value": it.native_meeting_id}], kids=[
                        ui.state(key="stopped_in", tag="Stopped", one="You took {brand} out.", more="The transcript up to then is in the player at the bottom.", off="busy", busy_quiet="on", phase="ended", verb="start", word="send_back")])])])]),
        ui.adopt(text="Suggested title", label="Use it", field="title", value=it.suggested_title, current=it.title),
        # A scheduled record displays only the preparation pane.
        ui.tabs(id="meeting", kids=[
          ui.tab(label="Prep", first_when=it.status, first_among="scheduled", solo="on", kids=[
           # no bot in the call, or the calendar's link is one the bot cannot open (a wrapper page around a Zoom link): send it from
           # here, with the meeting's own link pasted
           ui.section(title="Use a different meeting link", when=it.status, among="scheduled", look="plain", fold="on", kids=[
               ui.command(label="Send {brand}", connection="vexa-meetings", call="bot.start", ask="meeting_url", placeholder="Paste the call's Zoom, Meet or Teams link", link="about")]),
           # Read the brief first when the columns stack.
           ui.columns(kids=[
            ui.column(wide="on", kids=[
              # a bot's record of a planned call (same_call): the brief is on the planned one, for the person only; a link there, as
              # the page cannot read a record two links away
              ui.section(title="Brief", quiet="on", look="plain", when=view.plan["/0/prep"], among="ready", kids=[
                ui.text(value="Your brief is on the planned call:"), ui.refs(items=view.plan, empty="")]),
              # a call still ahead with no brief asked
              ui.section(title="Prep", quiet="on", look="plain", when=it.status, among="scheduled", until=it.prep, kids=[
                ui.text(value="No brief yet.")]),
              # ready, and no Brief this sign-in can read: it is private to the one that wrote it
              ui.section(title="Brief", quiet="on", look="plain", when=it.prep, among="ready", unless=view.brief, kids=[
                ui.text(value="The brief is private to the account that wrote it.")]),
              # what to watch out for, grouped as the agent tagged it (act, dont, know); a brief with no tags reads as one list
              ui.section(title="Before the call", quiet="on", look="note", when=it.prep, among="ready", kids=[
                ui.list(items=view.brief["/0/watch_out"], look="bullets", tags="act|dont|know", only="act", split=" — ", source="Learned:")]),
              ui.section(title="", look="compact", kids=[
                ui.section(id="prep-goal", title="Goal", quiet="on", look="plain", when=it.prep, among="asked|ready", kids=[
                  ui.text(value=view.brief["/0/goal"]),
                  ui.section(title="", look="bare", quiet="on", unless=view.brief["/0/goal"], kids=[ui.text(value=view.preps["/0/wanted"])])]),
                ui.section(id="prep-agenda", title="Agenda", quiet="on", fold="on", when=it.prep, among="ready", kids=[
                  ui.list(items=view.brief["/0/agenda"], look="numbered", split=" — |: ", mark="you|You speak")]),
                ui.section(id="prep-questions", title="Questions", quiet="on", fold="on", when=it.prep, among="ready", kids=[
                  ui.list(items=view.brief["/0/questions"], look="bullets", tags="room|after", only="room", split=" — "),
                  ui.list(items=view.brief["/0/questions"], look="bullets", tags="room|after", only="none", split=" — ")])])]),
            ui.column(kids=[
              # until the call is over: after it, the companies linked are also those that only came up in it
              # the brief's own lines first (write_brief asks for each); a brief without them: the company's record
              ui.section(title="Company", quiet="on", look="plain", once=view.brief["/0/leadership"], when=it.status, among="scheduled|requested|joining|awaiting_admission|active", kids=[
                ui.refs(items=view.companies, look="rows", quiet="on"),
                ui.section(title="", look="bare", quiet="on", unless=view.companies, kids=[ui.text(value=view.brief["/0/company"])]),
                ui.kv(dense="on", rows=[{"label": "Job to be done", "value": view.brief["/0/job"]}, {"label": "Industry", "value": view.brief["/0/industry"]},
                                        {"label": "Headcount", "value": view.brief["/0/headcount"], "as": "count", "note": view.brief["/0/headcount_note"]}, {"label": "Funding", "value": view.brief["/0/funding"]},
                                        {"label": "Leadership", "value": view.brief["/0/leadership"], "as": "names", "references": view.companies["/0/team"]}, {"label": "Website", "value": view.companies["/0/sites/0/url"], "as": "link"}]),
                ui.section(title="Leadership", quiet="on", look="plain", kids=[ui.refs(items=view.companies["/0/leadership"], look="rows", quiet="on")])]),
              ui.section(title="Company", quiet="on", look="plain", once=view.companies, unless=view.brief["/0/leadership"], when=it.status, among="scheduled|requested|joining|awaiting_admission|active", kids=[
                ui.refs(items=view.companies, look="rows", quiet="on"),
                ui.kv(dense="on", rows=[{"label": "Job to be done", "value": view.companies["/0/needs/0/name"]},
                                        {"label": "Industry", "value": view.companies["/0/industry/0/name"]},
                                        {"label": "Website", "value": view.companies["/0/sites/0/url"], "as": "link"}]),
                ui.section(title="Leadership", quiet="on", look="plain", kids=[ui.refs(items=view.companies["/0/leadership"], look="rows", quiet="on")]),
                ui.kv(dense="on", rows=[{"label": "Also", "value": view.companies["/1/name"]},
                                        {"label": "Job to be done", "value": view.companies["/1/needs/0/name"]},
                                        {"label": "Industry", "value": view.companies["/1/industry/0/name"]},
                                        {"label": "Website", "value": view.companies["/1/sites/0/url"], "as": "link"}]),
                ui.section(title="Leadership", quiet="on", look="plain", kids=[ui.refs(items=view.companies["/1/leadership"], look="rows", quiet="on")])]),
              ui.section(title="Who you're talking to", quiet="on", look="plain", once=view.people, kids=[ui.refs(items=view.people, look="rows", quiet="on")]),
              ui.section(title="Who you're talking to", quiet="on", look="plain", unless=view.people, kids=[ui.list(items=view.brief["/0/people"], look="bullets", split=" — ")])])]),
           # the rest of the brief, side by side under it
           ui.columns(kids=[
            ui.column(kids=[
              ui.section(title="Don't", quiet="on", look="plain", when=it.prep, among="ready", kids=[
                ui.list(items=view.brief["/0/watch_out"], look="bullets", tags="act|dont|know", only="dont", split=" — ", source="Learned:")]),
              ui.section(title="Watch out for", quiet="on", look="plain", when=it.prep, among="ready", kids=[
                ui.list(items=view.brief["/0/watch_out"], look="bullets", tags="act|dont|know", only="none", split=" — ", source="Learned:")])]),
            ui.column(kids=[
              ui.section(title="Good to know", quiet="on", look="plain", when=it.prep, among="ready", kids=[
                ui.list(items=view.brief["/0/watch_out"], look="bullets", tags="act|dont|know", only="know", split=" — ", source="Learned:", limit="3", more="Show all")])]),
            ui.column(kids=[
              ui.section(title="After the call", quiet="on", look="plain", when=it.prep, among="ready", kids=[
                ui.list(items=view.brief["/0/questions"], look="bullets", tags="room|after", only="after", split=" — ")])])]),
           ui.section(title="", look="bare", when=it.status, among="scheduled", kids=[
              ui.section(title="No transcript", look="plain", behind=it.started_at, kids=[
                   ui.text(value="No transcript is linked to this planned call.")]),
              ui.section(title="Recap", quiet="on", look="plain", kids=[ui.thread(items=view.summary, empty="", look="prose")]),
              ui.section(title="Action points", quiet="on", look="plain", once=view.actions, kids=[
                   ui.refs(items=view.actions, look="checks", moves="on", reasons="dismiss=Not an action|Too vague|Wrong owner|Already done")]),
              ui.section(title="Notes", quiet="on", kids=[ui.thread(items=view.notes, empty="", by="day")])])]),
          ui.tab(label="Call", first_when=it.status,
                 first_among="requested|joining|awaiting_admission|active|stopping|completed|failed", kids=[
            ui.command(label="Send {brand}", connection="vexa-meetings", call="bot.start", ask="meeting_url",
                       placeholder="Paste the call's Zoom, Meet or Teams link", when=it.status, among="failed|cancelled"),
            # the call on the left; beside it, the call's own box: who was there and their companies, each a link to its
            # page, live and after
            ui.columns(kids=[
              ui.column(wide="on", kids=[
                # a call whose time passed while only scheduled: the bot was not in it
                ui.section(title="No transcript", look="plain", when=it.status, among="scheduled", behind=it.started_at, kids=[
                    ui.text(value="{brand} wasn't in this call, so there is no transcript.")]),
                ui.table(columns=[{"key": "platform", "label": "Platform"}], rows=view.words, opens="words", press="Transcript"),
                # the transcript's drawer: unfolded while in the call, its reads stream while it is going on; no player before the
                # recording; the line it says before words
                ui.drawer(id="words", title=row.title, sub=row.status, open="first", unfolds="active",
                          # the head's word per status: none while on its way or waiting, whose line below says it, nor while in
                          says=[{"value": "scheduled", "text": "Planned"}, {"value": "requested", "text": ""}, {"value": "joining", "text": ""},
                                {"value": "awaiting_admission", "text": ""}, {"value": "active", "text": ""}, {"value": "stopping", "text": "Leaving"},
                                {"value": "completed", "text": "Completed", "mark": "done"}, {"value": "failed", "text": "Not recorded"},
                                {"value": "cancelled", "text": "Cancelled"}, {"value": "deleted", "text": "Deleted"}, {"value": "no_show", "text": "Nobody came"}], streams="active|joining|awaiting_admission|requested", kids=[ui.transcript(lines=view.lines, empty="No words were transcribed in this call.",
                    connection="vexa-meetings", call="recording.media", node=row.key, media=view.rec["/0/media"], origin=view.rec["/0/origin"], live=row.status, names=it.participants,
                    waiting="active|joining|awaiting_admission|requested", says=[{"value": "active", "text": "Listening. The transcript appears as people speak."},
                                          {"value": "awaiting_admission", "text": "{brand} is waiting to be let in. The transcript starts once it is in the call."},
                                          {"value": "requested|joining", "text": "{brand} is on its way. The transcript starts once it is in the call."},
                                          {"value": "failed|cancelled", "text": "Nothing was recorded."}])]),   # said whenever there are no lines; neutral, as a bot that got in and then failed has none either
                # live, the brief stays in view: what not to say, then the agenda
                ui.section(title="What not to say", quiet="on", look="plain", when=it.status, among="active", kids=[
                    ui.list(items=view.brief["/0/watch_out"], look="bullets", tags="act|dont|know", only="dont", split=" — ", source="Learned:", limit="3", more="Show all")]),
                ui.section(title="Agenda", quiet="on", look="plain", when=it.status, among="active", kids=[
                    ui.list(items=view.brief["/0/agenda"], look="numbered", box="on", split=" — |: ", mark="you|You speak")]),
                # once the call ended and until a recap is written: what is there so far, each part ticked as it lands; the parts
                # after the transcript come only from the person's own agent
                ui.section(title="So far", look="plain", when=it.status, among="stopping|completed", unless=view.summary, recent=it.ended_at, kids=[ui.steps(items=[
                    {"label": "Transcript", "value": it.segments}, {"label": "Exchange", "value": view.exchange},
                    {"label": "Action points", "value": view.actions}, {"label": "People", "value": view.people}])]),
                # while the bot is in the call and no turn is written yet, the turns' place waits, listening
                ui.section(title="What they told each other", look="plain", when=it.status, among="requested|joining|awaiting_admission|active",
                           unless=view.exchange, kids=[
                    ui.text(value="The exchange builds here as people talk: questions, answers, objections and action points, with people and topics linked as they come up."),
                    ui.thread(items=view.exchange, hides=view.hides, empty="Listening", look="cards", ghost="on", tones=view.people, more_tones=view.companies, kinds=view.topics)]),
                ui.section(title="", look="bare", when=it.transcription_outcome, but="no_output", kids=[   # no recap offered of a call where nothing was heard
                ui.section(title="Recap", quiet="on", look="plain", when=it.status, among="completed", unless=view.summary, behind=it.ended_at, kids=[
                    ui.text(value="No recap yet. Ask your agent to recap this call.")])]),
                # after: the recap under its heading, then the call's actions; every name in it that is one of the call's records is a link
                ui.section(title="Recap", quiet="on", look="plain", kids=[ui.thread(items=view.summary, empty="None", look="prose", tones=view.people, more_tones=view.companies, kinds=view.topics)]),
                ui.section(title="Next", quiet="on", look="bare", kids=[ui.thread(items=view.next, empty="", look="prose", tones=view.people, more_tones=view.companies, kinds=view.topics)]),
                ui.section(title="Actions", quiet="on", look="plain", when=it.status, among="stopping|completed", kids=[
                    ui.refs(items=view.actions, look="checks", moves="on", reasons="dismiss=Not an action|Too vague|Wrong owner|Already done")]),
                # live, the turns so far are open under their title and count, and a press to fold them stays through every update; in full after
                ui.section(title="What they told each other", quiet="on", look="plain", fold="open", count=view.exchange, once=view.exchange,
                           when=it.status, among="requested|joining|awaiting_admission|active", kids=[
                    ui.thread(items=view.exchange, hides=view.hides, empty="None", look="cards", dense="on", tones=view.people, more_tones=view.companies, kinds=view.topics)]),
                ui.section(title="What they told each other", quiet="on", look="plain", when=it.status, but="requested|joining|awaiting_admission|active", kids=[   # not live: any other status, an empty or unknown one too
                    ui.thread(items=view.exchange, hides=view.hides, empty="None", look="cards", tones=view.people, more_tones=view.companies, kinds=view.topics)]),
                ui.section(title="Notes", quiet="on", kids=[ui.thread(items=view.notes, empty="No notes yet", by="day")])]),
              ui.column(kids=[
                # live, the action points as they come (tick to accept, × to dismiss), then what was mentioned, a line a kind, each
                # record an inline link
                ui.section(title="Action points", quiet="on", look="plain", when=it.status, among="active", kids=[
                    ui.refs(items=view.actions, empty="None yet", look="checks", moves="on", reasons="dismiss=Not an action|Too vague|Wrong owner|Already done")]),
                ui.section(title="Mentioned", quiet="on", look="plain", when=it.status, among="active", kids=[
                    ui.refs(items=view.people, look="groups", groups="person=People", quiet="on"),
                    ui.refs(items=view.companies, look="groups", groups="company=Companies", quiet="on"),
                    ui.refs(items=view.topics, look="groups", groups="product=Products|technology=Products|*=Concepts", quiet="on")]),
                ui.section(title="Who was there", quiet="on", look="plain", kids=[ui.refs(items=view.people, look="rows", quiet="on")]),
                ui.section(title="Companies", quiet="on", look="plain", kids=[ui.refs(items=view.companies, look="rows", quiet="on")])])])]),
          ui.tab(label="Actions", count=view.actions, kids=[
            ui.section(title="Action points", look="plain", more="All actions", more_href="?t=ActionPoint&m={id}", kids=[
                ui.refs(items=view.actions, empty="No action points yet: they land here from the call.", look="checks", moves="on",
                        reasons="dismiss=Not an action|Too vague|Wrong owner|Already done")])]),
        ]),
    ])
