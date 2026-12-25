- **Dashboard: sign-in says plainly when the account service is down.** When admin-api could not be
  reached, the sign-in page told the person to check `VEXA_API_URL`, a server setting and not the one
  at fault. The page now says the service cannot be reached and to try again later; the dashboard's
  log names the reason and `VEXA_ADMIN_API_URL`.
