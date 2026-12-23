- **The dashboard is the web client of every deployment; the terminal is gone.** Compose serves it on
  `DASHBOARD_PORT` (13000), Lite on 3001 and the Helm chart as `dashboard.*`; a values file that still has a
  `terminal` block is refused with the keys to move. Google and Microsoft sign-ins are admitted only when
  the provider confirms the email address (`email_verified`; on a shared Microsoft tenant `xms_edov`), and
  the login page says when that is the reason. Registration is closed unless `ALLOW_REGISTRATIONS=true`.
  Sign-in through a generic OpenID Connect provider, zero-login, the Meeting Canvas and the admin claim
  screen went with the terminal. See [Who may sign in](/authentication#who-may-sign-in-to-the-dashboard).
