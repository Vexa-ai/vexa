# Captured Zoom web-client pages

Pages captured from `app.zoom.us/wc/<id>/join?wpk=…` on 2026-10-21 and trimmed to what the join
reads; meeting ids, tokens and asset version paths replaced. `../prejoin-state.test.ts` plays them in the
order Zoom serves them.

- `zoom-joining-shell.html` — the web client's "Joining Meeting..." loading shell.
- `zoom-hold-host-meeting-in-progress.html` — the self-refreshing hold page shown while the host's
  account is in another meeting.
- `zoom-app-only-made.html` — NOT captured: made from the reported wording of the page Zoom serves a
  browser for a meeting only the Zoom app may enter.
- `zoom-not-in-call-made.html` — NOT captured: made from the title of the window that a bot's log named on
  2026-12-27 ("Joining Meeting Timeout or Browser restriction") and from the elements the code reads (the
  Leave button, the footer, the modal and its title class). The real window's text below its title and its
  buttons are not known. `../window.boundary.test.ts` plays it, and puts other windows in its place.
- `zoom-prejoin-react.html` — the React pre-join with the name field and Join button.
