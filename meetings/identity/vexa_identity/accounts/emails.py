"""One spelling of an address: trimmed and lower-cased, for a row being created now."""

def normalise_email(email: str) -> str:
    """The address as this service STORES it, for a row it is creating now.

    An address is one account whatever case it was typed in, and every lookup here already
    folds case. Folding on the READ side alone leaves two holes the folding cannot close:

      * two concurrent `POST /admin/users` with `Anna@x` and `anna@x` both miss the lookup and both
        insert — the read fold has no way to serialise them. Stored folded, the SECOND one collides
        with the `users.email` UNIQUE index that already exists, and `create_user` re-resolves it to
        the first row. The race closes on a constraint rather than on timing.
      * `lower(email)` cannot be unique while the stored values disagree in case, so the functional
        index that would enforce one-address-one-account for good stays non-unique until an operator
        reconciles the rows an instance already holds (schema/MIGRATION-0007-users-email-lower.md).

    NEW ROWS ONLY. Nothing here rewrites an address already stored: an existing row's case is the
    case its person typed, mail already goes there, and a migration that rewrote every address to
    chase an index would be changing data to suit a query plan."""
    return (email or "").strip().lower()
