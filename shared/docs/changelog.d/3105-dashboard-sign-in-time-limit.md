- **Dashboard: sign-in no longer waits without end on a stalled account service.** When admin-api sent
  its headers and then stopped, the sign-in request waited with no limit. Its 15-second limit now holds
  until the whole answer is read.
