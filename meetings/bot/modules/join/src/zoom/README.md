# join/src/zoom — Zoom **web client** join flow

Enter a Zoom meeting via the **web client only** (`buildZoomWebClientUrl` → join). No
native Zoom SDK (proprietary, Cat-X under P17 — deliberately not promoted). `join.ts`, `hosts.ts`
(the domains that are Zoom's own: `zoom.us`, `zoom-x.de` and their subdomains),
`prejoin-state.ts` (what the page shows before the name field), `admission.ts`, `window.ts` (what stands over the page), `leave.ts` (popup dismissal), `removal.ts`, `incoming-video.ts`, `selectors.ts`. Imports host
symbols from `../_host`, `playwright`, and Node builtins only.

Before the name field the page is read on every poll until it settles (`prejoin-state.ts`): Zoom
replaces the first page with `…/join?wpk=…`, and what lives there can be the pre-join, the "Error -
Zoom" host-not-started page, a sign-in page, the anti-bot wall, or a self-refreshing hold page ("The host has another
meeting in progress"). A hold is waited out within the 10-min host budget (then `zoom_prejoin_held`,
outcome `lobby_timeout`); a page that offers only the Zoom app, which is what an end-to-end encrypted
meeting shows, ends as `zoom_app_only` (outcome `denial`, not retried) once it has stayed 8 s; a page that is none of these for 30 s ends as `name_input_missing`
(outcome `join_failure`) with the page's URL, title and text in the message.

When the link carries no passcode and the meeting has one, the form shows a passcode field (`#input-for-pwd`) and keeps
Join disabled. The bot fills it, or ends as `passcode_required` when it was given none. When Zoom
marks the field invalid after Join, the join ends as `password_wrong`.

A Join button that stays disabled is not waited on for ever: the bot reads what the form holds, closes a
banner or dialog that came late and what lies over the name field (by its close button, else with Escape), fills the passcode and the name once more, and waits again. It does none of this on a page that refuses the bot: the wall for bots, a
sign-in request or a captcha is never closed. When the form still stands after that, the join ends as `join_disabled` (outcome
`join_failure`) and says what the form lacks: name length, passcode field, captcha,
and the tag, id, role and classes of what covers it. Nothing typed is in the message.

After Join, `admission.ts` tells two refusals apart. Zoom's anti-bot wall ends as `zoom_requires_rtms` (outcome
`denial`). A page that only asks to sign in, with none of the wall's words, is a meeting for signed-in users and ends as
`auth_required` (outcome `auth_session_missing`). Neither is reported as `blocked`: the run ends at once.

A Leave button means the call only when nothing says otherwise over it (`window.ts`). Zoom's window "Joining Meeting Timeout or
Browser restriction" ends the wait, after two reads in a row, as `zoom_join_failed` (outcome `join_failure`). A window whose
words the bot does not know means "not in yet": the popup sweep closes it if it can, and the page is read afresh on the next
poll. The log says once which kind it was: the bot's selectors that matched and the number of buttons. If the window is still
there when the wait ends, the join ends as `zoom_page_covered` (outcome `join_failure`), not as a waiting room that nobody
answered. The windows Zoom shows over a running call (`zoomHarmlessWindowTexts`), the cookie banner and the microphone dialog
hold nothing up. In the call, `removal.ts` ends the
call when that same window stays for `removalMisses` reads in a row, 3 by default, about 9 s.

`incoming-video.ts` (`stopZoomIncomingVideo`) turns participants' video off once the bot is in the
call, through the footer More menu's "Stop Incoming Video", and confirms the item then reads "Start
Incoming Video". The bot needs only the audio and the active-speaker tile; each camera that is on
otherwise costs a software video decode inside the bot's CPU limit. The active-speaker containers
and their name footers stay in the DOM with video off. The bot calls it after admission unless the
invocation sets `videoReceiveEnabled: true`.
