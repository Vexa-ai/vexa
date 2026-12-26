- **Dashboard: a wrong public address is named as the setting that holds it.** With sign-in mail set up
  and `NEXT_PUBLIC_APP_URL` not a web address, the dashboard refused to start and blamed
  `NEXTAUTH_URL`; with `NEXT_PUBLIC_APP_URL` written as spaces, it refused although `NEXTAUTH_URL` was
  right. It now names `NEXT_PUBLIC_APP_URL` when that is the value it read, and a blank one is left
  for `NEXTAUTH_URL`.
