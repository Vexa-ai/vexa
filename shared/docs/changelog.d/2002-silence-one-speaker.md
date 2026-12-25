- **Silence one person in the recording when their words are erased.** `POST /meetings/{meeting_id}/speakers/erase` takes
  `"recordings": "silence"`. Only what the transcript gives to others by name is kept, away from every time the person may
  have spoken. A recording whose times cannot be trusted, and one with a picture, is refused with the reason. It is done in
  the background; `data.recording_silencing` says how far it is. `"raw_capture": "delete"` deletes the raw capture with the
  same request. See [Silence the person in the recording](/how-to/retention#silence-the-person-in-the-recording).
