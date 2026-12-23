# join/src/msteams: the Microsoft Teams join

**One idea.** Take a bot from a Teams meeting link into the meeting as an anonymous guest, say
truthfully how that ended (in, waiting, denied, or stopped before it asked), and take it out again.

The folder only drives and reads the meeting page. It records nothing and stores nothing. What it
needs from outside comes through one file, `../_host` (the logger, the bot's settings, the
callbacks to the host, the join policy), plus `../shared` and `playwright`.

## Reading order

| File | Its one idea |
|---|---|
| `join.ts` | The join, top to bottom: open the link, reach the pre-join screen, set it up, press "Join now". Start here. |
| `auth-redirect.ts` | Is the page still on the meeting? A sign-in page or a foreign host ends the join with a typed error. Pure. |
| `prejoin-ready.ts` | Get to the pre-join screen, clearing the dialogs and the permission gate in the way. |
| `prejoin-setup.ts` | Set up the pre-join: camera off, display name, computer audio. Best effort. |
| `join-now.ts` | Press "Join now". A button that stays disabled, or cannot be pressed, ends the join; the audio/video dialog after the click is cleared. |
| `prejoin-blocked.ts` | The typed error for a "Join now" that could not be pressed, and Teams' rule for a guest's name. Pure. |
| `anonymous-refusal.ts` | A meeting that takes no anonymous guests: Teams says so only in the page console. |
| `modals.ts` | The one place that clears the "Are you sure you don't want audio or video?" dialog. |
| `admission.ts` | The verdict after "Join now": already in, waiting in the lobby, denied, timed out. |
| `admission-signals.ts` | The four things the page can say about admission, each read once. |
| `removal.ts` | Watch for the bot being removed or the meeting ending; tell the caller once. |
| `leave.ts` | Leave: let recording stop, tell the host, click the way out. |
| `selectors.ts` | Every screen element the folder reads or clicks, as named lists. Constants only. |

The tests are in this folder's `tests/`, named for the file they prove, and run without a browser, over a
page stand-in: `npx tsx src/msteams/tests/<name>.test.ts`.

## How the files depend on each other

```
join.ts ──► prejoin-ready.ts ──► auth-redirect.ts
        ──► prejoin-setup.ts ──► prejoin-blocked.ts
        ──► join-now.ts ───────► prejoin-blocked.ts, modals.ts
admission.ts ──► admission-signals.ts, modals.ts
leave.ts, removal.ts
                 every file with a page ──► selectors.ts
```

`auth-redirect.ts`, `prejoin-blocked.ts` and `selectors.ts` import nothing from this folder's
other files and touch no page.

## How a join can end

| Ending | What the caller gets | Where it is decided |
|---|---|---|
| In the meeting | `waitForTeamsMeetingAdmission` returns `true` | `admission.ts` |
| The host said no | `AdmissionError("denial")` | `admission.ts` |
| Still in the lobby when the time ran out | `AdmissionError("lobby_timeout")` | `admission.ts` |
| The link led to a Microsoft sign-in page | `TeamsJoinRedirectError`, `teams_auth_redirect` | `auth-redirect.ts` |
| The page left both the meeting's host and Teams | `TeamsJoinRedirectError`, `teams_off_meeting_origin` | `auth-redirect.ts` |
| Teams kept "Join now" disabled, or it could not be pressed | `TeamsPreJoinBlockedError`, `teams_prejoin_blocked` | `join-now.ts`, `prejoin-blocked.ts` |
| Nothing on the page said in, lobby or denied | a plain `Error` | `admission.ts` |

The two `Teams…Error` endings are deliberately not `AdmissionError`. No host was asked to admit
the bot, so they are not admission verdicts; and as plain errors their message, which starts with
the reason code, travels onto the bot's terminal `lifecycle.v1` event as its reason text. No
contract changes for either.

None of these messages carries an address with its query: a Teams link holds the meeting passcode
there. Addresses are logged and reported as origin and path only (`redactUrl`).

## The display name rule

Teams accepts only letters, numbers, spaces and `- ' . _ @` in a guest's display name, and keeps
"Join now" disabled for any other character. The live button decides; the rule in
`prejoin-blocked.ts` only adds a warning to the log and the refused characters to the error.
The name comes from the bot's settings (`BotConfig.botName`). For operators:
"Bot participant name" on the documentation's configuration page and
its troubleshooting page.

## What other folders use

Only through the module's front door, `src/index.ts`, never by a deeper path:
`joinMicrosoftTeams`, `waitForTeamsMeetingAdmission`, `checkForTeamsAdmissionSilent`,
`prepareForRecording` (as `prepareForTeamsRecording`), `leaveMicrosoftTeams`,
`startTeamsRemovalMonitor`, `TeamsJoinRedirectError`, `TEAMS_AUTH_REDIRECT`,
`TEAMS_OFF_MEETING_ORIGIN`, `TeamsJoinRedirectReason`, `isMicrosoftLoginUrl`, `isTeamsMeetingUrl`,
`TeamsPreJoinBlockedError`, `TEAMS_PREJOIN_BLOCKED`, `teamsDisplayNameDisallowedChars`.
