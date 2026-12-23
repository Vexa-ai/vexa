# minutes/ — the Minutes shell

The browser app people use day to day: three columns — the **chats** rail on the left (a meeting is a
chat too), the **conversation** with the agent in the middle, and the **pages** it reads and writes on
the right. Minutes adds no logic of its own; every action goes through the documented APIs. The
person-facing guide is [`shared/docs/docs/minutes/`](../../../../shared/docs/docs/minutes/overview.mdx).

By concern:

- **Frame** — `MinutesShell.tsx` (the three columns, folding and resizing), `Rail.tsx` and `chats.ts`
  (the chats rail: chats and meetings in one list, rows keyed `c:<id>` / `m:<id>`), `chatOrder.ts`
  (the saved rail order), `ChatName.tsx` (renaming), `ContextBar.tsx` (the chat's name, kind and
  workspace chips), `AccountBadge.tsx`, `Collapse.tsx`, `roomView.ts` (which page is in front), `deepLink.ts` and `arrival.ts`
  (`?ask=` / `?meeting=` / `?view=` links and the first visit), `scaffold.ts`,
  `ScaffoldRefusalCard.tsx`.
- **Pages** — `PagesPanel.tsx`, `Navigator.tsx` and `navigatorApi.ts` (the workspaces and files list),
  `NavCalls.tsx` and `callsList.ts` (the navigator's Files | Calls switch and the calls list, read from the meeting list), `CallName.tsx` and `callRename.ts` (renaming a call, through meeting-api's annotate route, owner only),
  `pageDelete.tsx` (Delete, its confirm, and the Undo note),
  `MarkdownEditor.tsx` (editing in place), `assetDrop.ts` (images), `mermaidPreview.ts`,
  `WorkspaceReadmePanel.tsx`, `workspaceReadme.ts` and `workspaceFrontPage.ts` (a workspace's front
  page), `ExtendAction.tsx` and `extend.ts` (Extend and Create as background jobs; a text selection's
  **Ask about this**, which drafts a quote into the chat), `machinery.ts` (what a reader is not shown
  as files), `deskPanel.ts` and `deskTouch.ts` (the right panel when a chat names no page).
- **Meetings** — the meeting view and its header are `canvas/MeetingView.tsx` and
  `canvas/MeetingViewHeader.tsx`. Here: `MeetingPageHeader.tsx` (the header a meeting's note file
  shows in the pages panel, and `OPEN_MEETING_CHAT`), `MeetingControls.tsx`, `meetingNote.ts` (where
  the notes are), `livePin.ts` (a live meeting's tab pinned first in every chat while it runs),
  `RecordingPlayer.tsx` and `meetingPlayback.ts` (playback that follows the transcript).
- **Chat helpers** — `ProposalChips.tsx` and `proposals.ts` (suggested next moves),
  `FlowProposalAct.tsx`, `PoliciesAct.tsx`.
- **Connections and workspaces** — `ConnectionsPanel.tsx`, `OAuthConnectionForm.tsx`,
  `SecretConnectionForm.tsx`, `DestinationHost.tsx` and `connectionHosts.ts` (a secret's destination host and its first-use
  confirmation), `connectionEvents.ts`,
  `connectionStyles.ts`, `GitConnection.tsx`, `AttachRepo.tsx`.
- **Bot accounts** — `browserSession.ts` (the open event, the live-view URL with the VNC password in
  the fragment only, `startBrowserSession`), `BrowserSessionView.tsx` (the live sign-in browser and
  its status, mounted once in the shell), `BotAccounts.tsx` (the Bot accounts section of the
  Connections page: list, sign in, sign in again, delete). Guide:
  [`shared/docs/docs/minutes/bot-accounts.mdx`](../../../../shared/docs/docs/minutes/bot-accounts.mdx).
- `vocabulary.ts` (the product's words for its surfaces), `tokens.ts` (design tokens), `types.ts`,
  `mockPhases.ts` (layout fixtures); tests in `__tests__/`.

Minutes sits ABOVE `surfaces/` and `data/`: it composes them, and no surface imports it. What a
surface or a page renders from here it reaches by kind — `register.tsx` registers the policy and
proposal acts (`ui-kit/policyDoc` kinds) and the GitHub connection card Settings shows
(`surfaces/tokens.tsx`'s `GITHUB_CONNECTION_KIND`); the composition root (`app/App.tsx`) imports it.
