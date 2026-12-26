- **Zoom refusing the bot is no longer shown as a person's refusal.** When Zoom shows "Automated bots aren't allowed", or
  lets only its own app in, `data.join_evidence.reason` is `platform_join_refused`, and the dashboard says that the platform
  refused the bot. `completion_reason` stays `awaiting_admission_rejected`. A Zoom page that only asks to sign in now ends as
  `auth_session_missing` instead. The bot no longer reports `needs_help` just before such an end. See
  [Completion reasons](/troubleshooting/completion-reasons#a-zoom-meeting-that-refuses-automated-bots-zoom_requires_rtms).
