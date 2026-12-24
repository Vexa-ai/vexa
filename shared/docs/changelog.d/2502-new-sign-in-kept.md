- **A bot account signed in again stays signed in when an older bot ends signed out.** A bot started on the
  account's previous sign-in that ended `auth_session_missing` marked the account `signed_out`, and every bot on
  the new sign-in then lost its profile write-back; the account is now left as it is. A check that finds a
  signed-in account still signed in no longer moves its `verified_at`, since it is no new sign-in.
