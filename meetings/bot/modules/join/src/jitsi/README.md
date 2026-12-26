# join/src/jitsi — Jitsi Meet join flow

Enter a Jitsi Meet room on whatever **deployment** the URL names (meet.jit.si is only the canonical
public one — the host is never rewritten; `buildJitsiMeetingUrl` appends hash-config overrides only:
receive-only mutes + the bot's display name). Admission and removal prefer the app's own runtime
verdict (`APP.conference.isJoined()`) over DOM heuristics. `join.ts`, `admission.ts`, `leave.ts`,
`removal.ts`, `selectors.ts`, `frame.ts` (the one frame the app lives in: the page, or the `<iframe>` of an
embed such as JaaS or Brave Talk; every check and action goes there. Frames are asked in parallel, each for
at most a second, so one that never loads holds nothing up. The room password goes only to a frame of the
meeting's own host, `meet.jit.si`, `8x8.vc`, or a host listed in `VEXA_MEETING_HOST_ALLOW`), `tests/url.test.ts` (the URL-builder golden). Imports host symbols from
`../_host`, `playwright`, and Node builtins only.
