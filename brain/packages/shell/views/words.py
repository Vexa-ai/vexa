from pkg import Words


# Every word the Shell itself puts on screen, one or two English words each; everything else on screen is a value from the API.
# The compiler writes them to contracts/words.json, which the panel reads once; no ui file holds a word of its own.
class ShellWords(Words):
    sign_out = "Sign out"     # the sidebar foot: ends this sign-in
    workspace_packages = "Packages"   # a group's page, for one who may change it: its packages, each with a switch (SetWorkspacePackages)
    package_always = "Always on"      # that list: the tooltip of a package that is never switched off
    pin_page = "Pin"          # a record page's top bar: the page goes in the person's own sidebar
    unpin_page = "Unpin"      # the same press on a page already pinned
    pinned_page = "Pinned"    # that press's word while the page is pinned (aria-pressed; a press unpins)
    named_call = "Call"   # a bare call id in a text, until its record's name is read
    named_record = "Record"   # a bare record id in a text, until its name is read
    share_page = "Share"      # the page bar's last press: copies <ref_at>/<its id>/space for the agent; sends nothing outward
    ref_update = "Update"
    record_facts = "Facts"    # a record page's Fields: what its label and value rows are called to a screen reader
    record_fields = "Fields"  # a record page's extra fields under the Facts box (facts marked aside), to a screen reader
    sources_head = "Sources"  # a record page's Sources heading: Sources · 4
    note_only = "Only you"    # a record's private note (Note): its label, beside “nobody else sees this”
    note_name = "Note"        # a record's private note (Note): its box's name to a screen reader
    note_edit = "Edit note"   # a record's private note (Note): the note's own press, its name and tooltip
    ref_view = "New view"     # a list's ref press: copies <ref_at>/<the list>/view
    copy_ref = "Copy ref"     # a list row's ref press, on hover, and the page bar's icon press: copies <ref_at>/<its id>/view
    ref_space = "New space"   # the sidebar's ref press: copies <ref_at>/<the person's id>/space
    person_unlinked = "Not linked"   # a call's participant chip with no Person record linked to the call
    add_new = "Add"           # a list's add, before what one row is (its first column's name): “Add person”
    loading_more = "Loading more"   # a list's foot while its next rows are read (TablePage)
    live_resume = "Resume"    # Live: a stopped job's press, copies its own ref again
    live_retry = "Retry"      # Live: a failed job's press, copies its own ref again
    live_stopped = "Agent stopped"     # Live: a claimed job whose beat is older than 90 s
    live_listening = "Agent listening" # Live, look listen: claimed and not stopped
    live_watching = "Agent watching"   # Live, look watch: claimed and its beat fresh
    pinned_section = "Pinned" # the sidebar's heading over the person's pinned pages
    prim_meetings = "Meetings"   # the sidebar's four primitives: every package's entry folds under one,
    prim_crm = "People"             # by its Entry's under = "<id>", else under Settings; never by a branch on a name
    prim_spaces = "Spaces"
    prim_wiki = "Wiki"
    graph_table = "Table"
    graph_related = "Connected records"
    graph_shared = "Shared"
    graph_explore = "Explore"
    graph_clear = "Clear selection"
    graph_prev = "Previous records"
    graph_next = "Next records"
    graph_link = "Linked"
    graph_rel_105 = "Attended"
    graph_invitee = "Invitee"
    graph_role_source = "Leadership"
    graph_rel_102 = "Works at"
    graph_rel_103 = "About"
    graph_rel_165 = "Links to"
    graph_rel_166 = "Cites"
    graph_rel_134 = "With"
    graph_rel_168 = "Works in"
    graph_rel_150 = "Owes"
    graph_rel_in = "In"
    overview_home = "Home"
    activity = "Activity"
    activity_updates = "Updates"
    activity_filter = "Record type"
    activity_all = "All types"
    activity_zoom_in = "Zoom in"
    activity_zoom_out = "Zoom out"
    activity_fit = "Fit graph"
    activity_latest = "Latest updates"
    activity_paused = "Paused"
    activity_added = "Added"
    activity_linked = "Linked"
    activity_changed = "Changed"
    activity_open = "Open record"
    activity_retry = "Reconnecting"
    activity_loading = "Connecting"
    now_section = "Now"          # the sidebar's heading over a call that is live now
    theme = "Theme"           # the setting: light, dark, or the system's
    light = "Light"
    dark = "Dark"
    system = "System"
    group = "Group"           # the current group's switch
    count = "Count"
    sum = "Sum"
    more = "More"
    move_up = "Move up"         # a sidebar item's menu, and Alt+Up on it: the person's own order
    move_down = "Move down"     # and Alt+Down
    reset_order = "Reset order" # the sidebar back to the packages' order
    item_options = "Options"    # the press that opens an item's menu
    hide_entry = "Hide"         # an item's menu: off the sidebar, into Hidden under More
    hidden_entries = "Hidden"   # under More: the items the person hid, each with Show
    show_entry = "Show"         # back on the sidebar, where it was
    edit_sidebar = "Edit sidebar"   # More's foot and an item's menu: every entry in one place, to order, move, hide and show
    in_sidebar = "In sidebar"       # Edit sidebar's first part: what is in the sidebar, in the person's order
    done_editing = "Done"           # closes Edit sidebar
    undo_last = "Undo"              # Edit sidebar's status line: puts the last change back
    into_more = "Into more"         # an item's menu: from the sidebar to under More
    into_sidebar = "Into sidebar"   # and from under More back into the sidebar
    all_pages = "All data"   # Settings' last group, closed: every page the sidebar does not list, then Hidden and Edit sidebar
    more_admin = "Admin"   # under More: the agent and admin pages (an Entry's admin = True), after the person's work
    show_all = "Show all"
    timeline_planned = "Planned"    # the timeline's states and its legend: a bar not begun (dashed)
    timeline_running = "Running"    # under way, inside its plan (filled, ▸)
    timeline_done = "Done"          # finished (hollow, struck, ✓)
    timeline_late = "Late"          # under way past its planned end (striped, !)
    timeline_crit = "Sets finish"   # the left edge: this job sets when the plan finishes
    timeline_now = "Now"            # the line at now
    timeline_waiting = "Needs you"   # a top lane's planned job past its start (amber, ●), and its name
    timeline_later = "+{n} later"   # beside a lane: the jobs past the window, the nearest named
    timeline_earlier = "{n} earlier"   # under a lane's name: the jobs that ended before the window
    timeline_jobs = "{n} jobs"      # a span: a run of jobs past the lane's rows
    nothing_here = "Nothing here"   # a list address that names no list   # a long dated thread: the rest of it             # a long line, clamped: shows the rest in place
    less = "Less"             # and clamps it again
    none = "None"             # a list or table with no rows, when the page names no empty word of its own
    nothing_yet = "Nothing yet"   # a layer block (ViewWords) whose facts are not written yet: it still draws, with this line
    expand = "Expand"         # a compact graph opens large, in a side panel (phone: a sheet)
    open_full = "Full page"   # a list's side panel: the record on its own page
    back = "Back"             # the side panel's way back to the page's own drawer it took the place of (one side panel)
    peek_width = "Panel width"   # the side panel's grip: drag, arrow keys, a double press gives its own width
    close = "Close"           # and closes again; a drawer's Close
    create_found = "Mentioned in"   # a create dialog's press over the calls that already mention the new name, for assistive tech
    fold = "Collapse"         # a drawer folds to its head line (Expand opens it again)
    copy = "Copy"             # a drawer's lines as plain text, to the clipboard
    copied = "Copied"         # and said so, for a moment
    copy_link = "Copy link"   # Share and Join: a link to send, to the clipboard
    share_with = "Invite"   # Share: opens the invite
    share_address = "Their email"   # Share: the address an invite is for
    share_make = "Make link"   # Share: writes the invite, shows its link
    share_let_in = "Let in"   # Share: a guest's link back, opened here: see on this record alone
    share_not_now = "Not now"   # Share: that offer put away, nothing written
    share_who = "Shared with"   # Share: the people this record is shared with
    join_ask = "Join"   # the guest's Join page: makes their link back
    open_actions = "Open actions" # a record page's box of open actions: “Open actions · 3”
    last_call = "Last call"   # a record page's card of the last call with this record
    live = "Live"             # a drawer whose call is going on now
    transcript = "Transcript" # a drawer with no title of its own, named for assistive tech
    unknown_speaker = "Unknown speaker"   # a transcript turn nobody was named for
    speaker_n = "Speaker {n}"   # a transcript turn nobody was named for: the next speaker after the named ones
    latest = "Latest"         # a live drawer scrolled up: back to its newest line
    play_from = "Play from"   # a moment's button: plays the call from that second
    resize = "Resize"         # a drawer's edge, named for assistive tech
    play = "Play"             # a recording's player: plays from where it is
    pause = "Pause"           # and stops there
    position = "Position"     # the player's scrubber, named for assistive tech
    speed = "Speed"           # the player's speed: 1×, 1.5×, 2×
    graph = "View connections"           # the large graph's panel, named for assistive tech
    menu = "Menu"             # phone: opens the sidebar
    upcoming = "Upcoming"     # a list's planned rows still ahead
    up_next = "Up next"
    not_recorded = "Not recorded"   # a planned row whose time passed with no bot
    time = "Time"             # an upcoming call's when: the time it starts
    not_yet = "Not yet"       # an upcoming row's blank column (no brief asked)
    everyone = "Everyone"     # a board's Owner filter: every owner's cards
    from_ = "From"            # a board narrowed to one call's cards: From: <its title>, beside All to clear it
    cant_check = "Can't check"   # a column worked out from links (view.linked) that no read could prove: never the stored value
    tomorrow = "Tomorrow"     # an upcoming day's group: the day after today
    late = "Late"             # a list grouped by due: the rows past their due time
    later = "Later"           # a list grouped by due: due after tomorrow
    past = "Past"             # and the rest, under them
    bot_late = "No bot"   # a planned call whose time came, with no bot in it yet
    bot_joins = "Bot joins"   # a planned call's switch: a bot is sent when it starts
    calendar = "Calendar"     # Settings: the person's calendar connection
    connect = "Connect"
    disconnect = "Disconnect"
    connected = "Connected"
    unconnected = "Not connected"   # Settings: a calendar not yet connected
    account = "Account"             # Settings' first card: who is signed in
    person_name = "Name"            # their name, as their sign-in gives it
    email = "Email"                 # the address they sign in with
    this_browser = "This browser"   # where they are signed in now, with its Sign out
    set_up = "Set up"               # the set-up page (Onboarding) and the Getting started link to it
    onboard_me = "Onboard me"       # the sidebar's first item until the person's own agent has onboarded them (?p=onboard)
    use_both = "Both"
    use_continue = "Continue"
    use_change = "Change"
    name_it = "Name it"             # Set up's first step: the workspace's name and the person's role
    your_role = "Your role"
    saved = "Saved"
    save = "Save"
    workspace = "Workspace"         # the sidebar's switch, with Developer
    developer = "Developer"
    dev_docs_go = "Open docs"
    not_saved = "Not saved"
    first_meeting = "First meeting" # its last card
    go_to = "Go to"                 # the set-up page's last press: Go to <the first list>
    to_do = "To do"                 # a set-up step not done yet
    done_step = "Done"              # a set-up step done
    check_it = "Check it"           # the set-up page: a question that proves the agent reads this brain
    claude_code = "Claude Code"   # the one command that connects Claude Code
    codex_cli = "Codex CLI"   # the commands that connect Codex CLI
    it_works = "It answered"        # the person says the agent answered
    sentences = {
        "graph_empty": "No visible connections here",
        "graph_page": "Records in this view",
        "graph_partial": "Some connections are omitted",
        "graph_hint": "Select a record to trace its connections",
        "hub_categories": "Category",
        "hub_people": "Person",
        "hub_companies": "Company",
        "hub_calls": "Meeting",
        "hub_call_fields": "kind,title,name,goal,platform,status,started_at,ended_at,duration_seconds,participants",
        "hub_listing_fields": "kind,title,name,text,lead,about,subject,started_at",
        "hub_task_fields": "kind,title,due,owner_name,meeting,stage",
        "hub_task_due": "due",
        "hub_task_todo": "todo",
        "hub_task_waiting": "waiting",
        "hub_task_done": "done",
        "hub_task_complete": "Completed",
        "hub_task_wait": "Waiting on others",
        "hub_task_progress": "{done} of {total} tasks due today are complete",
        "hub_task_expand": "Show all {total}",
        "hub_task_collapse": "Show fewer",
        "hub_actions": "ActionPoint",
        "hub_articles": "Article",
        "hub_spaces": "Space",
        "hub_prep_label": "Meeting prep",
        "hub_daily_label": "Daily overview",
        "hub_profiles": "ModelProfile",
        "hub_fallback_role": "meetings",
        "hub_home_view": "Home view",
        "hub_saved_views": "Saved views",
        "hub_source_key": "meeting",
        "hub_widget_keys": "live,tasks,recent,activity,next,wiki,spaces",
        "hub_presets": "hub_daily_label:spaces|hub_prep_label:spaces,wiki",
        "hub_default": "Default Home",
        "hub_fallback": "Untitled meeting",
        "update_model_changed": "The search model changed. Review the connection and submit again.",
        "update_scope_off": "To send this text for paid web search, enable web updates and set spending limits. You can also queue an ordinary update here.",
        "update_scope_unknown": "Could not verify paid search. You can still queue an ordinary update.",
        "update_settings": "Web search settings",
        "hub_loading": "Loading…",
        "hub_error": "Couldn’t load this section",
        "hub_next": "Up next",
        "hub_live": "Live now",
        "hub_activity": "Meeting activity",
        "hub_reset": "Reset",
        "hub_period": "calls in 14 days",
        "hub_minutes": "min",
        "hub_due": "Due today",
        "hub_recent_wiki": "Recently updated in Wiki",
        "hub_past": "Recent meetings",
        "hub_tasks": "Open actions",
        "hub_library": "Team knowledge",
        "hub_topics": "Browse topics",
        "hub_knowledge": "Search by article, summary, topic or owner",
        "hub_index_fields": "kind,name,lead,infobox",
        "hub_index_link": "162",  # Base.Within
        "hub_index_meta": "infobox",
        "hub_index_owner": "Owner",
        "hub_index_group": "Category",
        "hub_index_results": "Articles",
        "hub_primary": "hub_actions,hub_people,hub_companies",
        "hub_other_tabs": "More",
        "hub_group_field": "stage",
        "hub_teams": "Spaces",
        "hub_all": "View all",
        "hub_today": "Today",
        "hub_more": "Load more",
        "hub_no_match": "No matching results",
        "hub_ready": "No upcoming meetings",
        "hub_none": "Nothing to show yet",
        "activity_lede": "See how recent changes connect across your workspace.",
        "activity_graph": "Recent records and their connections",
        "activity_clear": "Clear selection",
        "activity_count": "{records} records · {links} connections",
        "activity_empty": "No recent records",
        "activity_selected": "{title} · {links} connections",
        "package_off": "{package} isn't switched on for this workspace",   # a list or record page of a package the workspace switched off
        "test_user": "Test user",                 # the band at the top while this tab is signed in as a test user
        "test_back": "Back to me",                # that band: the signed-in owner again
        "test_again": "Delete and start again",   # that band: back, that test user deleted, a new one
        "test_stop": "Delete and stop",           # that band: back, that test user deleted, and stay yourself
        "test_list": "Your test users",           # Settings, outside a test user: the ones you made that are still there
        "test_one": "Test user {n}",              # one of them: its short code
        "test_delete": "Delete",                  # its press: deleted, from your own sign-in
        "test_failed": "Couldn't switch: {why}",  # a test door's refusal, in its own words (too many this minute, ...)
        "acct_delete": "Delete my account",       # Settings' Account: the person's own Delete (the core's /api/account/delete)
        "acct_delete_how": "Everything you hold here is deleted after a waiting period. You can cancel until then.",
        "acct_delete_confirm": "Type your email to confirm",   # a normal account confirms with the address it signed in with
        "acct_delete_wrong": "That isn\u2019t this account\u2019s email. To confirm, type {email}",
        "acct_delete_due": "Your account will be deleted on {t}.",   # pending: the due time
        "acct_delete_cancel": "Cancel deletion",
        "acct_deleting": "Your account is being deleted.",
        "acct_delete_test": "Delete now (test user)",   # a test-marked account: gone within seconds
        "acct_delete_test_how": "This is a test user: deleting it removes it and everything it holds here within seconds.",
        "acct_delete_test_sure": "Delete this test user and everything it holds now?",
        "acct_delete_yes": "Delete now",
        "acct_not_now": "Not now",
        "acct_failed": "Couldn't do that: {why}",   # the account door's refusal, in its own words
        "test_mark_title": "Test users",   # the operator's own Settings card: their test users, marked by email
        "test_mark_how": "A test user is a normal account you sign into with another Google account. Mark it by its account id (its Settings shows it): its own Delete then removes it within seconds.",
        "test_mark_id": "Its account id",
        "test_mark_bad": "That isn\u2019t an account id. Copy it from the test account\u2019s Settings.",
        "test_mark_self": "That\u2019s your own account.",
        "acct_id": "Account id",
        "test_mark_on": "Mark as test user",
        "test_mark_off": "Unmark",
        "test_mark_none": "None marked yet.",
        "share_how": "Type their email, then send them the link. When they open it and sign in, they send you a link back: open it to let them in.",   # Share
        "share_asks": "asks to see this",   # Share: after the address the invite is for
        "join_title": "Join",   # the guest's Join page (?p=join)
        "join_lede": "You were invited to see something shared with you.",
        "join_back": "Send this link back to the person who invited you. Once they let you in, it shows in your sidebar.",
        "join_bad": "This invite link is not complete. Ask for a new one.",
        "live_waiting": "Waiting for your agent",   # Live: the job is filed, no agent has it yet
        "live_updating": "Updating: {said}",        # Live: the agent's last beat is fresh; {said} its one line
        "live_failed": "Agent couldn't finish",     # Live: the job failed; Retry beside it
        "listen_none": "No agent listening",   # Live, look listen: no agent has claimed the call's listen job (none, or filed and waiting)
        "listen_ask": "Ask agent to listen",        # Live, look listen: no job yet; copies <ref_at>/<the call>/listen
        "listen_stopped": "Agent stopped listening",  # Live, look listen: not claimed, or its beat stale; Resume beside it
        "watch_none": "No agent watching",   # Live, look watch: no agent has the feed's watch job (none, waiting, done, failed, closed)
        "watch_ask": "Ask agent to watch",   # Live, look watch: copies <ref_at>/<the feed>/watch
        "live_heard": "Agent stopped, last heard {t}",   # Live, looks listen and watch: claimed, its beat older than 90 s; {t} the beat's time; Resume beside it
        "ref_copied": "Copied. Paste it to your agent",   # a ref press: the pill, for a few seconds, when the words have no {agent} sentence or no names
        "ref_copied_to": "Copied. Paste it to {agent}",   # the pill: {agent} cycles the names below; a press that only copies a reference (Copy ref, a chip)
        "ref_copied_update": "Copied. Paste it to {agent} to update this page",   # the pill after Update and Ask agent (intent update)
        "ref_copied_view": "Copied. Paste it to {agent} to make a new view",   # the pill after New view (intent view)
        "ref_copied_write": "Copied. Paste it to {agent} to write this up",   # the pill after a write ref (intent write: the agent researches it and makes its page)
        "ref_copied_space": "Copied. Paste it to {agent} to make a space",   # the pill after New space and Share (intent space: the agent asks the goal, then makes or adds to a space)
        "ref_copied_listen": "Copied. Paste it to {agent} to listen to this call",   # the pill after Ask agent to listen, Resume (intent listen)
        "ref_copied_watch": "Copied. Paste it to {agent} to watch this feed",   # the pill after Ask agent to watch, Resume (intent watch)
        "copy_by_hand": "Copy this:",   # the pill when no clipboard took the text (an embedded browser with no clipboard-write permission): the text follows, selected, to copy by hand
        "ghost_heard": "The transcript is coming in. The exchange fills in here once your agent follows the call.",   # a live call's empty exchange while its transcript already has lines
        "close_mark": "\u00d7",   # the by-hand copy pill's close press
        "ref_wait": "Preparing\u2026",   # a ref press's own word while its job is filed and its line copied (never a press that does nothing for 3 s)
        "ref_hand": "Copy it below",   # a ref press's word when no clipboard took the line: the pill holds it to copy by hand
        "ref_done": "Copied \u2713",   # a ref press's own word for 4 s after it copied (compose.refDone), then its word again
        "ref_agents": "Claude, ChatGPT, your agent",   # the copied pill's cycling names, in turn
        "sources_overdue": "{n} sources are overdue for review. Edit the instructions before queuing an update.",   # the bar's Update, warn
        "source_overdue_one": "{n} source is overdue for review. Edit the instructions before queuing an update.",   # the same, one source
        "update_tip": "Review the instructions for this update",
        "update_tool": "request_page_update",
        "layout_kind": "SavedView",
        "layout_create": "save_view",
        "layout_edit": "edit_view",
        "layout_new": "Save view",
        "layout_update": "Update view",
        "layout_preview": "Preview",
        "layout_compact": "Compact rows",
        "layout_default": "Standard rows",
        "layout_hidden": "Hide",
        "layout_visible": "Show",
        "layout_saved": "View saved",
        "layout_restored": "View restored",
        "layout_saving": "Saving view…",
        "layout_reset": "Default view",
        "layout_changed": "This view changed. Reopen it and request a new preview.",
        "layout_failed": "Couldn’t save this view. Try again.",
        "layout_invalid": "This preview doesn’t match the current view. Ask for a new one.",
        "layout_ask": "Ask agent to change this view",
        "layout_prompt": "Read panel_now and use preview_view for my current layout. Let me confirm in the panel.\n{q}",
        "update_cloud": "request_web_update",
        "update_capability": "session_tools",
        "update_role": "web_research",
        "shortcut_group": "Record actions",
        "shortcut_more": "More actions",
        "shortcut_web": "Research",
        "shortcut_industry": "Research industry context",
        "shortcut_link": "Copy for my agent",
        "shortcut_configure": "Customize actions",
        "shortcut_copy": "Copied",
        "shortcut_paste": "Request copied. Paste it to your agent.",
        "shortcut_customize": "Use my connected MCP to help me customize actions on all Company records. Ask which actions I want and where they should appear. Apply only to my personal settings.",
        "shortcut_industry_prompt": "Research the industry of this company. Summarize recent developments and explain their relevance. Cite dated public sources.",
        "shortcut_unavailable": "Cloud research is not available for this account.",
        "shortcut_scope": "Enable web search on your personal model connection.",
        "shortcut_sending": "Submitting research request…",
        "shortcut_verify": "Checking whether the request was saved…",
        "shortcut_unknown": "No confirmation yet. Retry checks the same request.",
        "shortcut_lookup": "Checking for active research…",
        "shortcut_update_key": "mcp-full-v2-",
        "shortcut_job_tool": "request_company_research",
        "shortcut_dispatch": "dispatch_mcp_task",
        "shortcut_again": "again_agent_job",
        "shortcut_access": "Enable Brain tools and web search in your model settings.",
        "shortcut_scope_label": "Research with my agent",
        "shortcut_authorize": "Research using your model and public search. The agent can read, edit and link related records using your Brain permissions.",
        "shortcut_job_pending": "Getting research task…",
        "shortcut_job_error": "Could not get the research task. Nothing copied.",
        "shortcut_job_prompt": "Execute this task via Brain MCP. Call get_node with id \"{id}\" and follow the AgentJob’s how for its about record. Use job_rules for the current practice. No browser navigation. {url}",
        "shortcut_job_open": "Open task",
        "shortcut_prompt_copied": "Copied. Paste it to your agent.",
        "shortcut_empty_prefix": "No cited findings returned.",
        "shortcut_empty": "No verified sources · No fields changed",
        "shortcut_failed": "Research stopped · Check search settings",
        "shortcut_checked": "Search complete · No fields changed",
        "shortcut_check": "Checking web search access…",
        "shortcut_retry": "Unable to refresh the research status. Retrying…",
        "shortcut_cost": "Uses your model for paid web research. Checks missing fields against the official site.",

        "update_record": "AgentJob",
        "update_research": "Web research",
        "update_cloud_default": "Search the public web for recent changes about this subject. Summarize verified facts with dates and cite reliable sources.",
        "update_cloud_hint": "Only this text goes to Claude for a paid web search. Keep private details out. People who can see the job can read the prompt and results.",
        "update_cloud_send": "Search and update",
        "update_cloud_next": "The cloud agent will post cited findings on this page. You can close it now.",
        "update_cloud_wait": "Waiting for the cloud agent",
        "update_cloud_busy": "Checking sources",
        "update_cloud_failed": "Update stopped",
        "update_cloud_done": "Research complete",
        "update_cloud_open": "View job",
        "update_heading": "Update this page",
        "update_instructions": "Instructions for this update",
        "update_default": "Check this page against its sources. Refresh outdated facts, fill gaps and cite each change. Keep accurate details and flag anything you can’t verify.",
        "update_kind_company": "Research this company on the web. Check its official site and reliable reporting. Update its business, headcount, funding and valuation. Cite dated sources for changes and flag unverified details.",
        "update_hint": "Edit the instructions or use them as written. A connected agent with web search can pick up this request.",
        "update_send": "Queue update",
        "update_error": "Couldn’t confirm the update. Retry with the same instructions to avoid a duplicate.",
        "update_queued": "Update queued",
        "update_next": "Waiting for an agent. To run it in your agent chat, copy the request and paste it there.",
        "update_copy": "Copy request",
        "update_line": "Claim job {job} with claim_agent_job. Read it with get_node. Follow its how and update practice. Search when requested, cite changes, use job_beat and finish_agent_job.",
        "copy_ref_tip": "Copy a reference to this page for your agent: {ref}",   # the bar's copy ref icon
        "ref_at": "@vexa",   # a ref's head: the agent's tool use_ref reads <ref_at>/<record id>/<intent>
        # a ref press files the agent's job itself (compose.refCopy), through the tool named here (data, never a name in the Shell's code):
        # ref_tool for a record's ref, ref_tool_list for a list's (list:<name>); each takes {ref, about, intent} and answers the job
        "ref_tool": "use_ref",
        "ref_tool_list": "use_list_ref",
        "ref_job": "Vexa job {job}: claim it with claim_agent_job (again_agent_job first if it is done), read it with get_node and do what its practice says. (ref {ref})",   # copied: the filed job's id
        "ref_call": "Vexa: call {tool} with ref {ref}, then follow the job it returns.",   # copied when the job could not be filed here
        "not_allowed": "Not done: from this sign-in you can add only to what is yours alone. Ask your agent in chat to do it; it can.",
        # Edit sidebar's status line (sidebar.js): what the last change did; {name} the entry's label
        "sidebar_moved": "Moved {name}",
        "sidebar_moved_one": "Moved",
        "sidebar_hid": "Hid {name}",
        "sidebar_back": "{name} is back",
        "sidebar_unpinned": "Unpinned {name}",
        "sidebar_reset": "Order reset",
        "sidebar_undone": "Undone",
        "sidebar_not_saved": "Not saved. Try again.",
        # a page's boxes (sentences.js, boxes.js, pages.js)
        "box_true": "All true",
        "box_failing": "{n} failing",   # a box whose sentences are true but whose rows show a red status (a source Failed): never “All true”
        "box_reading": "Reading\u2026",   # a box while its rows are read: under its skeleton lines
        "box_false": "{n} no longer true",
        "box_no_longer": "No longer true",
        "box_is_true": "True",
        "box_rewritten": "Rewritten",
        "box_cant": "Can\u2019t check",
        "box_checked": "Checked {t}",
        "box_updated": "Updated {r} \u00b7 {t}",
        "sourced_from": "from {source}, read {r}",   # Sourced: where a number came from and how long ago (r: box_ago_*)
        "sourced_agrees": "Checked: agrees",          # Sourced: the newest check agrees
        "sourced_higher": "Checked: {source} is {d} higher",   # Sourced: the read is above our ledger, by d
        "sourced_lower": "Checked: {source} is {d} lower",     # Sourced: the read is below our ledger, by d
        "sourced_noledger": "no ledger value",        # Sourced: nothing of ours to compare with
        # a press that asks an agent (Job): what happened to its request, read from the job it made
        "press_sending": "Sending\u2026",
        "press_queued": "Queued {t}",
        "press_queued_why": "your agent picks it up",
        "press_stuck": "Queued {n} min",
        "press_stuck_why": "no agent has taken it yet",
        "page_unfit": "Its page doesn\u2019t fit this app yet, so its fields are shown.",
        "press_stuck_do": "Waiting for an agent that can see it.",
        "press_running": "Running",
        "press_running_why": "taken {t}",
        "press_done": "Done {t}",
        "press_failed": "Failed {t}",
        "press_failed_why": "the job reported: {why}",
        "press_refused": "Refused",
        "press_refused_why": "you may not change this",
        "press_refused_do": "Ask its owner to give you change, or ask your agent in chat.",
        "press_notsent": "Not sent",
        "press_timeout": "Not sent",
        "press_timeout_why": "the brain did not answer in {s} s",
        "press_timeout_do": "Retry. If it keeps happening, the brain may be down.",
        "press_job": "Job",
        "press_retry": "Retry",
        "stage_empty": "Nothing in {stage} right now.",   # a list's stage tab with none: never the list's own “nothing yet”, which the other tabs' rows would belie
        "sourced_skipped": "{n} records without a number",  # Sourced: a ledger sum skipped records whose field is no number
        "sourced_partial": "only {group}'s members see every record",   # Sourced: the person is not in the sum's group: a part, never the whole
        "sourced_stale": "the read is older than {h} h",   # Sourced: the newest read is too old to check
        "sourced_failed": "the read failed: {e}",     # Sourced: the newest read carries an error
        "sourced_unread": "not read yet",             # Sourced: no read at all
        "sourced_nosource": "no source on the read",  # Sourced: a read that names no source or no time: never drawn as a number
        "box_ago_now": "just now",
        "box_ago_m": "{n} min ago",
        "box_ago_h": "{n} h ago",
        "box_ago_d": "{n} days ago",
        "box_why_old": "Its source hasn\u2019t been read in over a day.",
        "box_why_unread": "It doesn\u2019t say when its source was read.",
        "box_history": "History",
        "box_rests": "It rests on",
        "box_more": "{n} more",
        "more_failed": "The next rows did not load.",
        "more_denied": "You do not have access to the next rows.",
        "and_more": "and {n} more",           # a list cell of linked records past its first two
        "box_of": "{n} of {m}",
        "box_none": "Nothing answers this yet.",
        "box_building": "Waiting to be built: it\u2019s in your Claude inbox.",
        "job_waiting": "Waiting for your Claude \u00b7 ask it \u201cwhat\u2019s in my inbox?\u201d",
        "job_claimed": "Claude is working on it \u00b7 since {t}",
        "job_stuck": "Stuck since {t}",
        "job_failed": "Didn\u2019t work \u00b7 {why}",
        "job_done": "Done \u00b7 {why}",
        "progress_done": "{m} of {n} done",   # Progress, a plan's bar: the rows done of those counted; Updated is box_updated
        "progress_none": "Nothing planned yet",
        "progress_next": "Next: {name}",
        "progress_by": "by {t}",
        "progress_late": "late",
        "progress_never": "No updates yet",
        "box_unused": "Stale: not looked at in 14 days",
        "box_wakes": "Checks itself when you scroll to it.",
        "box_checking": "Checking\u2026",
        "box_rewritten_on": "Rewritten {d}",
        "box_rewrite": "No longer true. Claude will rewrite it next time you ask.",
        "box_recheck_cant": "Couldn\u2019t check this now. Last checked {d}.",
        "box_why_refused": "Its records couldn\u2019t be read.",
        "box_why_too_many": "There are too many records to count.",
        "box_why_quiet": "No new records have come in lately.",
        "box_why_empty": "There\u2019s nothing to count yet.",
        "contents": "Contents",                  # the Contents box's heading: a page's parts, in-page links
        "categories": "Categories",              # the bar at a page's foot: the groups it is in
        "link_unwritten": "Not written yet",     # a red link's hover: a [[Title]] no record has
        "link_make": "Write {title}",            # a red link that makes it: its hover
        "badge_private": "Private",              # Badge: a statement's or source's tier, grey text
        "badge_public": "Public",
        "badge_stale": "Stale",                  # the status dot's label: orange, past its interval
        "badge_fresh": "Up to date",
        "source_overdue": "{n} days overdue. Click Update at the top",   # a stale source's dot, its tip (Sources, with overdue)
        "source_due_tip": "{n} days overdue. Last read {read}, due again {due}. Click Update at the top to re-read it.",   # a stale source's dot, its tip (Sources, with seen_at and interval)
        "source_fresh_tip": "Up to date. Read {read}, due again {due}.",   # a fresh one's
        "sources_stale": "{n} stale",            # the Sources heading's count while any is stale: Sources · 2 stale
        "prose_stale": "Source {n}, {name} ({kind}), was due again {due} and wasn\u2019t re-read. What it says here is no longer taken as true.",   # Prose: a cited source gone stale, named by its id's name
        "prose_stale_bare": "Source {n}, {name}, was due again {due} and wasn\u2019t re-read. What it says here is no longer taken as true.",   # the same, a source with no kind
        "prose_cite_label": "Source {n}: {name}",   # a Prose's [n] link, its aria-label: the cited source's name
        "prose_warn": "\u26a0",                  # the mark before that line
        "note_sub": "nobody else sees this",     # a record's private note (Note): after Only you, muted
        "note_add": "Add a note\u2026",          # a record's private note, when there is none: the press, dashed underline
        "badge_update": "Update",                # the ref press inside a stale badge's detail
        "cite_call": "Call",                     # a citation's kind tag
        "cite_doc": "Doc",
        "cite_email": "Email",
        "cite_fact": "Fact",
        "cite_site": "Site",
        "cite_record": "Record",
        "stmt_stale": "No longer holds",           # a stale statement's panel: its head
        "stmt_was": "Was {was}, now {now}",       # what its source said when it was written, and now
        "stmt_when": "Changed {at} \u00b7 written {written}",   # when it went stale, and when the sentence was written
        "stmt_cant": "Can't be checked",          # a statement whose check can't run for this reader: never called true
        "stmt_why_refused": "you can't read its source",
        "stmt_why_too_many": "too many records to count",
        "stmt_why_quiet": "its source has not been read lately",
        "stmt_why_empty": "nothing to count yet",
        "stmt_why_bad": "its check is not well formed",
        "stmt_why_gone": "its source is gone",
        "stmt_mark": "What changed",              # the “!” press: its name for a screen reader
        "stmt_bang": "!",                         # that press's mark
        "stmt_one": "1 statement no longer holds",          # the article's top line
        "stmt_many": "{n} statements no longer hold",
        "stmt_bar_why": "Their sources changed since they were written. Each is still shown, marked.",
        "stmt_next": "Show next",
        "stmt_rw_head": "Proposed rewrite",       # a rewrite an agent proposed under a stale statement
        "stmt_rw_by": "by your agent",
        "stmt_accept": "Accept",
        "stmt_keep": "Keep as it was",
        "stmt_keep_note": "Keep leaves it marked stale, in History.",
        "stmt_rewritten": "Rewritten {t} by you",
        "stmt_kept": "Kept as it was",
        "stmt_refused": "Not rewritten: its words changed since this was proposed.",   # Accept refused (rewrite_statement's expect)
        "stmt_accepted_why": "accepted: {why}",   # rewrite_statement's why when a person accepts a proposal
        "stmt_keep_refused": "Not kept: it changed since you opened it.",   # Keep refused (dismiss_statement at an old rev: 409)
        "stmt_holds": "holds",                    # a References line: no statement citing it is stale
        "stmt_changed": "changed what the article says",   # a statement citing it no longer holds
        "infobox_live": "Live from the records \u00b7 read {t}",   # an infobox read from a record (of): its foot
        "live_read": "Read {t} from the {kind} record",           # a live value's hover
        "cite_read": "Read",                     # a citation read from a connection
        "part_gone": "a removed section",        # a change table's row whose part is no longer there
        "box_gap_needs": "Needs {what}",         # a gap card: a box with no rows because what it reads isn't there yet
        "box_gap_failed": "Failed",
        "box_gap_stale": "Late",
        "box_gap_never": "Never read",
        "box_gap_none": "No reader",
        "box_gap_empty": "None yet",
        "box_gap_fix_failed": "Its reader failed: {error}. This box fills in on the next read that brings rows.",
        "box_gap_fix_stale": "Its reader stopped running. This box fills in once it reads again.",
        "box_gap_fix_never": "Its reader hasn\u2019t run yet. This box fills in on its first read.",
        "box_gap_fix_none": "Nothing reads it yet. Give it a reader, and this box fills in on its first read.",
        "box_gap_fix_empty": "There are none in the brain yet. This box fills in once the first one comes in.",
        "box_gap_read": "Last read {r} \u00b7 {t}",
        "box_quiet": "{what} went quiet.",       # a box whose source stopped reading or failed: its rows dimmed under this line
        "box_quiet_from": "Last read {r} \u00b7 {t}. These numbers are from then, not now.",
        "box_quiet_never": "It hasn\u2019t read anything yet.",
        "box_behind": "{label} \u00b7 the {n} records counted",
        "box_why_bad": "It has no check that works.",
        "box_why_rests": "Something it rests on is no longer true.",
        "idea_build": "Build it",
        "idea_no": "Not this",
        "next_title": "What to do next",
        "next_lede": "Nothing happens until you say so.",
        "next_because": "Because of",
        "next_look": "Look",
        "next_will": "This is what will happen",
        "next_tool": "Action",
        "next_do": "Do it",
        "next_going": "Running",
        "next_not_now": "Not now",
        "next_details": "Details",
        "fig_not_now": "Not now",
        "fig_nothing_sent": "Nothing is sent until you say so.",
        "fig_cant_who": "Can\u2019t check who",
        "box_pick_all": "Select all {n}",
        "box_picked": "Go with {n}",
        "box_was_month": "{n} the month before",
        "box_was_week": "{n} the week before",
        "box_was": "{n} the time before",
        "box_people": "People",
        "no_word_since": "No word since {when}",
        "linked_by_name": "Not read: its link is named, not given by its code",   # a linked column whose link is a LinkKind's name (a saved list's own linked): the Shell matches codes only
        "linked_too_long": "Not read: a column name is longer than 40 characters",   # a linked column with fields whose <key>_<field> is too long
        "linked_not_read": "Not read: this linked column is not set as the Shell reads it",   # any other linked entry the Shell left out
        "len_h": "{h} h {m} min",   # a call's length on a phone's row
        "len_m": "{m} min",
        "len_hh": "{h} h",
        "due_by": "by {t}",           # a due cell, not yet past: by 18:00 (today or tomorrow), by 15 Dec (later)
        "due_late_min": "{n} min late",
        "due_late_hour": "1 hour late",
        "due_late_hours": "{n} hours late",
        "due_late_days": "{n} days late",
        "no_word": "No word yet",
        "start_lede": "Your calls, remembered. Your agent, informed. Each step takes a minute, and you can skip any.",
        "start_calendar": "So your agent can see who is coming and prepare a brief before each call. With a calendar package, {brand} also joins them on its own.",
        "start_agent": "{brand} works best inside the AI agent you already use: it reads your meetings, preps you and follows up.",
        "codex_line": "codex mcp add vexa --url {mcp} && codex mcp login vexa",   # Onboard me and Set up: Codex CLI's two commands as one line; {mcp}: this brain's MCP address
        "start_agent_how": "In Claude, open Settings, then Connectors, then Add custom connector, and paste this address. Sign in when Claude asks, with the account you use here.",
        "start_first": "Send {brand} to a call from Meetings: paste its link. Then try these in your agent.",
        "try_tomorrow": "What meetings do I have tomorrow, and what should I prepare?",
        "try_prep": "Prep me for my next call.",
        "check_agent": "Ask your agent: Who am I in Vexa?",
        # Onboard me (?p=onboard): the person's own agent fills their brain, asking their yes in its chat for each source
        "onboard_title": "Onboard me onto the brain",
        "onboard_lede": "Your own AI agent fills your brain: the people you meet, their companies and what was said, from your calls, calendar and email. It asks your yes before it reads each one.",
        "onboard_no_agent": "No AI agent yet? You can still start: {brand} joins your calls and keeps their transcripts. A recap is written by your own agent, or with a model key you add.",
        "onboard_no_agent_go": "Send {brand} to a call",
        "onboard_connect": "Connect your agent",
        "onboard_connect_how": "Add this brain to the AI agent you use, once.",
        "onboard_send": "Paste this into your agent",
        "onboard_send_how": "Copy the line and paste it into your agent's chat. It picks up your onboarding from it.",
        "onboard_wait": "Wait: your agent takes it from here",
        "onboard_wait_how": "Answer its questions in its chat. This page follows along.",
        "onboard_line": "Onboard me onto the brain: job {job}. Claim it with claim_agent_job, read it with get_node and do what it says. Not found: sign the connector in again as me.",
        "onboard_none": "Waiting for your agent to pick it up\u2026",
        "onboard_waiting": "Waiting for your agent to pick it up\u2026",
        "onboard_working": "Connected \u2713 Your agent is onboarding you. Answer its questions in its chat.",
        "onboard_asking": "Your agent is waiting for your answer in its chat.",
        "onboard_stopped": "No word from your agent for a while. If you closed its chat, paste the line into a new one.",
        "onboard_filed": "In your brain now",
        "onboard_filed_kinds": "Meeting|Person|Company",
        "onboard_filed_why": "Your agent writes who you meet, their companies and what was agreed, so you and {brand} have them before your next call. Open any to check it.",
        "onboard_next": "Try next",
        "onboard_next_skip": "Next tip",
        "onboard_tips_done": "That's all the tips. Everything else is in the menu.",
        "onboard_tip_call": "Send {brand} to a call: paste a Zoom, Google Meet or Teams link on your meetings list. It joins, and the transcript lands here; your own agent, once connected, writes the recap.",
        "onboard_tip_open": "Open {list}",
        "onboard_tip_calendar": "Connect your calendar, and your agent can read your calls ahead and who is coming to them. With a calendar package, {brand} joins them on its own.",
        "onboard_tip_research": "Ask your agent to research someone in your brain. Paste this into its chat:",
        "onboard_tip_research_line": "Research {name} in my brain: find what is public about them and write each finding there with its source.",
        "onboard_done": "Done \u2713 Your brain is filled.",
        "onboard_failed": "It did not finish. Paste the line into your agent's chat again.",
        "onboard_home": "Go to my meetings",
        "onboard_not_filed": "This could not be prepared. Reload the page to try again.",
        "newer_title": "This changed after you opened it. Which should stay?",
        "newer_only": "This changed after you opened it, so yours no longer fits. What you typed is still on the page.",
        "no_page": "This page doesn't exist.",
        "no_link": "This link doesn\u2019t open anything.",
        "search_agent": "Search my Vexa brain for {q} and tell me what it holds: people, companies, meetings and what was said.",
        "steps_done": "{n} of {m} done",
        "w_use_title": "What are you setting up Vexa for?",
        "w_use_workspace": "For me and my company",
        "w_use_api": "Building my own product",
        "w_use_own": "Our firm needs it on our own servers",
        "w_use_label": "What you use Vexa for",
        "w_dev_title": "Your API key and first bot",
        "w_dev_key": "Get your API key",
        "w_dev_key_go": "Open API keys",
        "w_dev_bot": "Send a bot to a call",
        "w_dev_hook": "Get the transcript",
        "w_dev_hook_go": "Webhooks and transcripts",
        "w_dev_docs": "Read the docs",
        "start_dev": "Make an API key and send your first bot from code; the Developer switch atop the menu takes you there any time.",
        "start_name": "Your company or team. Teammates who sign up with your domain can ask to join.",
        "w_workspace_name": "Workspace name",
        "role_founder": "Founder",
        "role_sales": "Sales",
        "role_success": "Customer success",
        "role_other": "Other",
        "w_selfhost_title": "Run Vexa inside your network",
        "selfhost_lede": "The whole product, workspace and API, on your servers with your model. Audio and records stay in your network.",
        "w_sh_compose": "Docker Compose",
        "sh_compose": "A pilot in an afternoon, on one machine.",
        "sh_compose_code": "git clone -b 1.0 https://github.com/Vexa-ai/vexa && cd vexa && docker compose -f meetings/shared/deploy/compose/docker-compose.yml up -d --build",
        "link_sh_compose": "https://github.com/Vexa-ai/vexa/tree/1.0/meetings/shared/deploy/compose",
        "w_sh_helm": "Kubernetes (Helm)",
        "sh_helm": "Your cluster, your ingress, your storage.",
        "sh_helm_code": "helm upgrade --install vexa meetings/shared/deploy/helm/charts/vexa -n vexa --create-namespace",
        "link_sh_helm": "https://github.com/Vexa-ai/vexa/tree/1.0/meetings/shared/deploy/helm",
        "w_sh_openshift": "OpenShift",
        "sh_openshift": "The same chart with its OpenShift profile, for clusters whose Pod Security is restricted.",
        "sh_openshift_code": "helm install vexa meetings/shared/deploy/helm/charts/vexa -f meetings/shared/deploy/helm/charts/vexa/values-openshift.yaml -f my-values.yaml",
        "link_sh_openshift": "https://github.com/Vexa-ai/vexa/tree/1.0/meetings/shared/deploy/helm/charts/vexa#openshift-and-multi-node-clusters",
        "w_sh_review": "Before your security review",
        "sh_licence": "Licence: Apache 2.0, the whole stack.",
        "sh_records": "Where each record lands: Postgres for records and transcripts, S3-compatible storage for recordings, Redis for the live feed, all in your network.",
        "sh_egress": "Egress: nothing leaves your network unless you point it at an outside model or service.",
        "sh_unit": "Transcription: your own unit on your GPU node; audio stays inside.",
        "w_sh_call": "Book a call with us",
        "link_sh_call": "https://vexa.ai",
        "use_lede": "This decides what you see first. You can add the other side any time from Settings, on the same account.",
        "use_workspace": "Remember our calls, keep people and companies up to date, and give it all to my agent.",
        "use_workspace_sees": "Meetings, people, companies, actions|Spaces to share with your team|Connect your calendar and your agent",
        "use_api": "Put meeting bots and transcripts into an app I'm building for my own users.",
        "use_api_sees": "Developer: your API key, bots, transcripts, webhooks|Your API key and a first bot in 5 minutes",
        "use_both": "I use Vexa for our meetings and I build on the API.",
        "use_both_sees": "The workspace first|A Workspace and Developer switch in the menu|One sign-in",
        "use_own": "Run the whole product, workspace and API, in your own network with your own model. Self-host or talk to us.",
        "use_hint": "Pick Building my own product when your company's customers use what you build; For me and my company when the meetings are your team's own. Your agent can read and change this too.",
        "dev_lede": "Everything here is also in the API. A bot joins a {platforms} call and streams its transcript to you.",   # {platforms}: Platforms' table (compose.js withPlatforms); none: left out
        "dev_key": "Make a key in your Vexa account. Keep it on your server, never in a browser.",
        "dev_bot": "One call sends a bot to a meeting; it joins in seconds.",
        "dev_bot_code": "curl -X POST https://api.cloud.vexa.ai/bots -H \"X-API-Key: YOUR_API_KEY\" -H \"Content-Type: application/json\" -d '{\"platform\": \"google_meet\", \"native_meeting_id\": \"abc-defg-hij\"}'",
        "call_removing": "Removing\u2026",
        "call_asking": "Asking\u2026",
        "start_joining": "Joining\u2026",
        "call_remove": "Remove {brand}",
        "call_elapsed": "{t} elapsed",   # the call bar's clock: time since the call started, never read as a time of day
        "call_remove_sure": "Remove {brand} from this call? The transcript stops here.",   # Remove Vexa asks first
        "call_remove_yes": "Remove",
        "call_keep": "Keep {brand}",
        "start_hint": "{platforms}",   # the services a link may name, from Platforms' table; none: empty
        "platforms_or": "or",         # the last two services in a list: “Meet, Zoom, Teams or Jitsi”
        "start_not_link": "That isn\u2019t a meeting link",
        "connect_first": "Connect your {brand} account first, then send it again",   # a door's “connect first”: a Connect press follows
        "start_in": "In {n} minutes",
        "start_in_one": "In 1 minute",
        "call_leaving": "{brand} is leaving the call\u2026",
        "call_left": "{brand} left the call.",
        "call_notes": "The transcript stays on this page.",
        "call_silent": "It heard no speech, so there are no notes.",
        "call_still": "{brand} is still in the call.",
        "call_remove_failed": "Removing it didn\u2019t work.",
        "call_joining": "{brand} is joining",
        "call_admit": "In your call, press Admit.",
        "call_host": "Not the host? Ask them to admit {brand}. You can leave this page; the call stays in Meetings.",
        "bar_waited": "Waiting {asked}",   # a state bar's more line while it waits to be let in: {t} how long (bar.admit)
        "call_shut": "{brand} wasn\u2019t let in",
        "call_step_plan": "Scheduled",
        "call_step_sent": "Sent",
        "call_step_let": "Let in",
        "call_step_rec": "Recording",
        "call_shut_rejected": "Someone in the call turned it away. Nothing was recorded.",
        "call_shut_timeout": "Nobody admitted it, so it left. Nothing was recorded.",
        "call_over": "{brand} was in this call.",
        "call_no_words": "{brand} was in this call and heard no speech.",
        "call_failed": "{brand} did not get into this call.",
        "plan_will": "{brand} will join at {t}",
        "plan_will_day": "{brand} will join on {t}",
        "plan_will_why": "Not sent yet. It has the link from the invite and goes in about a minute before the start.",
        "plan_now": "Send {brand} now",
        "plan_skip": "Don\u2019t send",
        "plan_off": "{brand} won\u2019t join this call",
        "plan_off_why": "You turned it off for this call. Your other calls are not affected.",
        "plan_account_off": "Joining calls is off for this calendar.",
        "plan_on": "Send it to this call",
        "plan_no_link": "{brand} can\u2019t join: no call link",
        "plan_no_link_why": "The invite has no {platforms} link. Paste one when the call starts.",
        "plan_paste": "Paste a link",
        "plan_paste_hint": "The call\u2019s {platforms} link",
        "plan_late": "{brand} is not in this call",
        "plan_late_why": "The call\u2019s time has come and no bot was sent.",
        "plan_by_hand": "{brand} won\u2019t join by itself",
        "plan_by_hand_why": "No connected calendar sends it to this call. You can send it when the call starts.",
        "plan_unknown": "We can\u2019t tell if {brand} will join",
        "plan_unknown_why": "Its calendar\u2019s settings could not be read.",
        "plan_not_saved": "That was not saved. Try again.",
        "plan_sent_slow": "{brand} was sent. Its record isn\u2019t here yet.",
        "plan_not_sent": "{brand} was not sent. Try again.",
        "words_listening": "Listening. The transcript appears as people speak.",
        "words_waiting": "{brand} is waiting to be let in. The transcript starts once it is in the call.",
        "words_joining": "{brand} is on its way. The transcript starts once it is in the call.",
        "send_back": "Send it back",
        "dev_hook": "Read the transcript as it is spoken, or get a webhook when the meeting is done.",
        "dev_docs": "The API reference, the bot lifecycle, and how to self-host.",
        "link_self_host": "https://docs.vexa.ai",
        "link_api_key": "https://vexa.ai",
        "link_webhooks": "https://docs.vexa.ai",
        "link_docs": "https://docs.vexa.ai",
    }
    appearance = "Appearance"       # Settings' cards: how the panel looks
    your_agent = "Your agent"       # the AI agent the person uses, connected over MCP
    connector = "Connector address" # this brain's MCP address, to paste as a custom connector
    integrations = "Integrations"   # and what it is connected to
    brand_own = "Meeting bot"       # Settings' card: the name the person's bot goes by in calls (brand_name on their Pins)
    brand_own_name = "Name"         # its row; the box's hint is the face's brand name, else the Shell's own
    side_hide = "Hide sidebar"   # desktop: the sidebar button folds the sidebar away (it then shows on hover)
    side_show = "Show sidebar"   # and keeps it open again
    search = "Search"         # the top bar's search field
    path = "Path"             # the top bar's breadcrumb, named for assistive tech
    tabs = "Main"             # phone: the bottom tab bar, named for assistive tech
    loading = "Loading"       # a page being read, named for assistive tech only
    stale = "Based on"                 # a sourced record: one it is About changed after it (host.js withStale)
    opened = "Opened"         # a list's column: when the record was made (its id's time)
    updated = "Updated"       # a list's column: its last write
    searching = "Searching"   # the search's one row while the core answers
    ask_agent = "Ask agent"   # the search's last row: the question, copied for the person's agent; and a move only its tool makes (a Move's by): copies <ref_at>/<the record>/update
    remove = "Remove"         # a filing chip's ✕: unfile it from that one
    sent = "Sent"             # a command the door took
    refused = "Refused"       # a command the door refused: its reason follows
    sign_in_expired = "Session expired"   # Settings, Write rules: its read refused while the person is of the operator group (their step-up lapsed, 600 s)
    sign_in_again = "Sign in"   # that card's press: the sign-in asks again (a step-up), then back to Settings
    locked = "Locked"         # a switch of that card, until the person signs in again
    state_on = "On"           # Settings, Write rules: a kind's state as the core holds it, read again after every press
    state_off = "Off"         # the same, off
    turn_on = "Turn on"       # the press beside an Off state
    turn_off = "Turn off"     # the press beside an On state
    all = "All"               # a list's tab: every stage of its Flow; a filter's every value
    any_time = "Any time"     # a list's time filter: every row
    any = "Any"               # a list's pick, before its field: Any platform
    attention = "Needs attention"   # a list's filter: the rows with a red or amber badge, and how many
    today = "Today"
    yesterday = "Yesterday"   # a list's group: the rows of the day before
    brand = "Vexa"            # the sidebar's top, beside the mark
    live_now = "Live now"     # a call going on now, in its card above the list
    open_live = "Open"        # that card's link to the call's page
    call_ended = "Ended"
    call_waiting = "Waiting"
    join = "Join"             # Start a meeting's dialog
    join_now = "Join now"     # a call not yet begun
    or_ = "Or"
    now = "Now"
    ask_again = "Ask again"
    try_again = "Try again"
    open_call = "Open call"
    open_record = "Open record"
    cancel = "Cancel"
    started = "Started"       # that card's start time, small: started 20:48
    last_7 = "Past week"
    last_30 = "Past month"
    no_match = "No matches"   # a filtered list with nothing left
    not_moved = "Not moved"   # a card's press the brain refused
    newer_now = "Current"         # a save over a value someone changed meanwhile: the one there now
    newer_yours = "Yours"     # and the one typed or pressed here
    newer_keep = "Keep current"
    newer_mine = "Keep yours"
    length = "Length"         # a list's column: how long a call ran
    missing = "\u2014"        # a value the API did not give: a neutral mark, never a word or a substitute value
    times = "\u00d7"          # a chip's count: "mail ×2"
    arrows = {"up": "\u2191", "down": "\u2193"}   # a table's sorted column
    dates = {                  # how a time reads (when.js): always UTC, the year left out in the current one, 24-hour time
        "locale": "en-GB",
        "day": {"timeZone": "UTC", "day": "numeric", "month": "short", "year": "numeric"},
        "dayThisYear": {"timeZone": "UTC", "day": "numeric", "month": "short"},
        "time": {"timeZone": "UTC", "hour": "2-digit", "minute": "2-digit", "hourCycle": "h23"},
        "join": ", ",
    }
