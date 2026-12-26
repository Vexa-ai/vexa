# calls/models

The Types of a call and what comes of it.

| File | Declares |
|---|---|
| `meeting.py` | Meeting: a call, from Meetings, from a calendar, or recorded by hand |
| `transcript.py` | Transcript: the right to read a call's words and sound, holding neither |
| `call_text.py` | CallText: the words of a call someone sent in themselves |
| `call_guests.py` | CallGuests: who a calendar invited to a call, by address |
| `shapes.py` | Participant: one person in a call, as the meetings service names them |
| `brief.py` | Brief: a planned call's goal, agenda, watch-outs and questions |
| `action_point.py` | ActionPoint: something a call agreed someone would do |
| `flows.py` | action: the stages of an action point (suggested, todo, waiting, done, dismissed) and its moves |
| `topic.py` | Topic: something that came up in a call and is worth its own record |
