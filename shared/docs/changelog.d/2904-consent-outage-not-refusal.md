- **A Google sign-in that fails on our side is no longer answered as refused.** When the credential store
  or Google's token endpoint was down at the end of connecting an account, the broker answered that the
  sign-in was refused. It now answers 503 (or 502) with reason `store_unavailable` or `provider_error`, and
  records the attempt as failed, not refused.
