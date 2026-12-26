# @vexa/teams-capture

**One idea:** Teams gives one mixed audio stream, so this module reads the meeting page to say **who** is speaking, and never invents a name it could not read.

It runs inside the Teams page, in two hosts: the bot (bundled into its page script) and the browser extension. It captures no audio. Three readers watch three parts of the page and each reports through callbacks:

```
participant tiles ──▶ speakers/  ──▶ onSpeaking(name, id, isEnd, tMs)     a hint: who started or stopped
                                 ──▶ onObservation(...)                   diagnostics, never a name
chat panel        ──▶ chat/      ──▶ onMessage({ sender, text }), onReadable(yes or no, why)
                  ◀── chat/      a line prepared for the host to type
caption renderer  ──▶ captions/  ──▶ onCaption({ speaker, text, tMs, stable })   diagnostic only
```

A tile becomes a hint only when three things hold: it carries Teams' voice-level outline, one of the ordered speaking indicators fires on it, and its display name passes the name guard. When any of the three is missing the module says which, as a typed observation with no page text in it. Unknown stays unknown.

## The tree

```
teams-capture/
  README.md                         this page
  package.json                      name, build and test scripts
  tsconfig.json                     adds the DOM lib
  src/
    index.ts                        the front door: everything a caller may import
    chat/
      reader.ts                     createTeamsChat: open the panel, say whether the chat can be read, report each new line once
      panel.ts                      the chat button, the meeting's own list and composer, and why there is none
      message.ts                    the lines on screen: sender, text without a quoted line, id, whose it is drawn as
      line-time.ts                  when a line was written, by its id or its datetime, and whether that proves anything
      line-order.ts                 which lines are new by their place, in a list that is drawn in parts
      own-lines.ts                  whether a line is the bot's own
      send.ts                       mark the composer and the send button for the host; say whether a line landed
      selectors.ts                  every selector of the chat, most trusted first
      text.ts, visible.ts           how texts are compared; whether a person could see an element and type in it
      index.ts                      the chat's door
      tests/                        the chat's tests, and page.ts: a page with a chat panel
    speakers/
      watcher.ts                    createTeamsSpeakers: find tiles, sample them, emit hints; the options and the handle
      selectors.ts                  every selector the speaker watcher uses; the one place they are written
      name-guard.ts                 the rule for what text may become a display name, and what counts as the same person
      tile-name.ts                  the display name one tile carries, and whether the tile is the bot itself
      roster-panel.ts               the names the open participants panel lists; it is never opened by the module
      participants.ts               one participant per canonical tile: its surface, its id, its cached name
      indicators.ts                 the ordered list of signs that a tile is speaking, and which one fired
      turns.ts                      samples become one start and one end per turn: hold, hysteresis, debounce, heartbeat
      scan.ts                       the periodic sweep: tiles found, tiles observable, roster names, coverage
      diagnostics.ts                the reports made when the watcher cannot do its job
      observations.ts               the vocabulary of those reports, and the health snapshot
      tests/                        the speaker watcher's tests
    captions/
      reader.ts                     createTeamsCaptions: poll the caption renderer, emit settled entries; options and handle
      selectors.ts                  caption renderer, author and text selectors, most trusted first
      presence.ts                   whether captions are there: unknown, active, lost, absent, recovered
      entries.ts                    author and text paired in page order; an entry is emitted once it stops changing
      observations.ts               the caption event, the availability reports, the health snapshot
      tests/                        the caption reader's tests
    producer-dom-trace/             recorded page states for the module's own tests; no host imports it
      schema.ts                     the tape format: header, tile-state row, limits, the reasons a tape is refused
      admission.ts                  the checks one record passes before it is admitted
      codec.ts                      parse a tape, write a tape; writing re-parses what it wrote
      fixtures/                     authored tapes (data)
      tests/                        the tape's tests
    tests/                          fake-dom.ts: the in-memory page the module's tests drive
```

## Reading order

1. `src/index.ts`, then `speakers/watcher.ts`: the wiring function is the whole life of the watcher.
2. `speakers/indicators.ts` and `speakers/turns.ts`: how a flickering page becomes one start and one end.
3. `speakers/name-guard.ts`, `tile-name.ts`, `roster-panel.ts`: where names come from and what is refused.
4. `speakers/scan.ts`, `diagnostics.ts`, `observations.ts`: what the watcher reports about itself.
5. `chat/reader.ts`, then `line-time.ts` and `line-order.ts`: which lines count.
6. `captions/reader.ts`, `producer-dom-trace/codec.ts`: two small readers, each alone.

## The chat

**What counts.** A meeting's chat may hold lines from before the bot came, and from earlier meetings of a series.

| The page says when a line was written | It counts |
|---|---|
| after the bot was let in (`admittedAt`) | always, also when it stood there before the reader was ready |
| before that | never |
| nothing that proves it | when it appears below what stood in the list at the first look |

The proof is Teams' message id, which is the server's time in milliseconds, or a `datetime` with a zone. The time a person sees is never read. The proof is as good as the clock `admittedAt` was taken from: with a clock that runs ahead, a line written in that gap is taken for old, and the log says so when it sees one. `onFirstLook(lines)` tells the host when the first look was, and the host says how long after the bot was let in. The first look is the first time two looks in a row see the same list, so a line with no proof that is written in those seconds does not count.

**Whether it can be read.** `onReadable(true, null)` comes after every line on screen that counts was reported. `onReadable(false, barrier)` comes once the chat could not be read for `patienceMs`:

| `barrier` | What the page shows |
|---|---|
| `no_button`, `button_disabled` | no way to open a chat |
| `panel_closed` | the panel is closed and was not opened |
| `nothing_shown` | an open panel with no list and nothing to write in |
| `no_access` | an empty list and nothing to write in |
| `no_list` | something to write in and no list |
| `other_chat`, `several_lists` | another chat than the meeting's, or more than one |
| `loading`, `unrecognised` | a list still being drawn; text in which no message is recognised |

The page does not say who closed a chat: an organisation that switches it off and one that closes it to guests may look the same. A chat that shows lines and takes none is readable, and `prepareTeamsChatSend` answers `composer: null`, `barrier: 'no_composer'`.

**Which chat.** One panel, opened by the meeting's own button. A list or composer in a pane named for a breakout room, the lobby or a channel thread, or carrying another chat's id than the first one read, is not touched. When the page gives neither a name nor an id, the module cannot tell a breakout room's chat from the meeting's.

**Writing.** Teams' composer is a rich-text editor (CKEditor) that ignores text put into its element from the page. The host fills `[data-vexa-chat-composer]` with Playwright's `fill`, which inserts the text as trusted input, clicks `[data-vexa-chat-send]` if it is there and enabled, and presses Enter in the composer otherwise. The text is one line: a line break may send it early.

The panel takes the place of the participants panel when it opens. The names of speakers do not come from that panel but from the tiles on the stage (`speakers/tile-name.ts`), and neither the module nor the bot ever opens it. What stands inside the chat's list is never taken for a participant (`speakers/scan.ts`): a line there is a list item with a person's name in it, as a row of people is.


## Dependencies

```
speakers/watcher ─▶ scan ─▶ participants ─▶ tile-name ─▶ name-guard
        │            │                         └────────▶ selectors
        │            ├─▶ roster-panel ─▶ name-guard, selectors
        │            └─▶ chat/selectors                 (where a line of the chat is no participant)
        ├─▶ turns ─▶ indicators
        └─▶ diagnostics ─▶ observations
chat/reader ─▶ panel, message, line-order, own-lines ─▶ selectors, text    message ─▶ line-time
chat/send   ─▶ panel, message, own-lines
captions/reader ─▶ presence, entries ─▶ speakers/name-guard        (the one rule for names is shared)
producer-dom-trace/codec ─▶ admission ─▶ schema
selectors.ts and schema.ts import nothing; observations.ts only a type
```

No file imports Node, Playwright or another module of the bot. Tests may import Node and `src/tests/fake-dom.ts`; `page.ts` and `tape.ts` in a `tests/` folder set up what its tests share.

A limit: the bot injects this module into the page as one script. With the code in several files the bot's page bundle is produced by its bundler from `src/index.ts`; no file is copied into the page alone.

## Tests

| Test, under `src/` | Proves |
|---|---|
| `chat/tests/message.test.ts` | sender, text, quoted lines, notices, whose line it is |
| `chat/tests/line-time.test.ts` | what proves a time and what does not |
| `chat/tests/old-lines.test.ts` | old lines never count and new ones do, with a proven time and without, scrolled and reopened |
| `chat/tests/reader.test.ts` | each line once, opening the panel, every barrier, own lines, no name or text in a log |
| `chat/tests/send.test.ts` | marks, landing, a chat that takes no line, a sent line known as the bot's own |
| `speakers/tests/indicators.test.ts` | each indicator fires, is named, and yields one start and one end |
| `speakers/tests/coverage.test.ts` | signal-absent, indicator-silent, found/observable/named counts |
| `speakers/tests/layouts.test.ts` | outline-only, stream-only and same-name layouts resolve one participant each |
| `speakers/tests/roster.test.ts` | roster names and coverage: duplicates, the bot's own tile, corroboration |
| `speakers/tests/roster-panel.test.ts` | the panel reader |
| `speakers/tests/tile-name.test.ts` | a participant's name read from a tile |
| `speakers/tests/name-guard.test.ts`, `name-drift.test.ts`, `name-unresolved.test.ts` | the name rules |
| `captions/tests/entries.test.ts` | host and guest shapes, one emission per entry, withheld speakers, tail flush |
| `captions/tests/presence.test.ts` | absent once, lost once, recovered, a throwing consumer |
| `producer-dom-trace/tests/admission.test.ts` | every refusal code, and the canonical round trip |
| `producer-dom-trace/tests/replay.test.ts` | an authored tape driven through the real watcher |

## Verify

```bash
pnpm --filter @vexa/teams-capture build
pnpm --filter @vexa/teams-capture test
node scripts/check-isolation.js    # imports only what it declares
```

The page reading itself is proven in a live Teams meeting; the tests here prove the rules on an in-memory page.
