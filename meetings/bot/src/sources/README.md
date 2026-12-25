# sources

The official ways into a meeting: the platform itself hands over the sound, the names and the events, and no browser opens.

`index.ts` is the table of them, `port.ts` is what each gives, and `unavailable.ts` is one that cannot be used. A source is a folder here that makes a `MeetingBackend`;
the lane, the speech-to-text, the transcript and the stop stay the bot's. A launch names its source in `source.kind` and
carries what this one meeting needs in `source.grant`.

Rules for a source:

- It says how its sound comes. `per_person`: every channel is one participant's own. A platform that hands over one mix of everybody says so
  (`sound: 'mix'`): the mixed lane then separates the voices and takes the names from who the platform says is speaking.
  A mix is never passed off as one person, and its silence is sent like any sound: the mixed lane tells the time by it.
- The grant is for one meeting. An app's secret never reaches the bot. Each secret in the grant is a string of its own, under a
  name that says so (`token`, `jwt`, `secret`, `signature`): that is how logs and fault texts know to hide it.
- Every reason it reports is a fixed word. No token, address or text of the platform is logged.
- A platform's SDK that may not be passed on stays out of this repository and its images.
