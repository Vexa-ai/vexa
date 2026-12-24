- **A dead bot is found on time when an external service authority is asked each minute.** Its answers no longer restart
  the wait after which meeting-api checks a silent bot (`RECONCILE_ACTIVE_GRACE_S`), so a meeting whose bot is gone ends
  and gives back its slot.
