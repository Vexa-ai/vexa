# calls/tools

The tools an agent uses on a call, by class name; an agent calls each in snake case (RecapCall is `recap_call`).

| File | Declares |
|---|---|
| `next_moves.py` | after and during a call: NextMoves, FollowCall, NameCall, SameCall, SuggestTitle, RecapCall, ExtractRecords, TellExchange, HideTurn, AddActionPoint, MetInCall, NotLinkedInCall |
| `coming_to_call.py` | people, companies and action points of a call: ComingToCall, CallWithCompany, AssignAction, SetActionSide, SetActionDue, ReassignAction, FinishAction, TellAbout, TalksAbout, MarkToCheck, Checked, RecapAgain, PrepCall, RedoPrep |
| `edit_brief.py` | the brief and its topics: EditBrief, AddTopic, CompanyCameUp, LinkTopic, TopicRunBy, TopicNextTo, TopicWithin, TopicBroughtUpBy, TopicSaid, KeepTopic, DropTopic, EditTopic, MergeTopic; and ReadTranscript |
| `set_auto_prep.py` | SetAutoPrep, WriteBrief, MetCompany |
| `templates.py` | the step templates PrepJob and PrepByHand, which file a prep job |
