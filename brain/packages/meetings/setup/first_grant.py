from pkg import Declaration


# ── Sign-in: the person's Grant on vexa-meetings, then Google's identity-only connect with the same account ──────────────────
class FirstGrant(Declaration):
    """the Grant sign-in writes for each person (core/api/signin.py account_nodes), its connect right after (sign_in_next), and
    the reader door's rules: a Transcript written by the writers, read only through these calls, bound to its own fields.
    automation: the identity this package's own automations run as, the one writer the core trusts for account_by_vexa_user.
    Every person's Grant is keyed by it, so a brain that has Grants keeps the identity they name (Package's identity)."""
    key = "account.first_grant"
    value = {"connection": "vexa-meetings",
             "automation": "@identity:automations:meetings",
             "days": 90, "service": "vexa", "kind": "Transcript", "writers": "@seed:meetings:group",
             # by_id: one sitting's words, bound to the Transcript's own vexa_id (transcript.get answers for the newest sitting of a
             # reused link); get stays until no reader uses it
             "reader_calls": {"transcript.by_id": {"meeting_id": "vexa_id"},
                              "transcript.get": {"platform": "platform", "native_meeting_id": "native_meeting_id"},
                              "transcript.live": {"platform": "platform", "native_meeting_id": "native_meeting_id"}},
             "collection": "transcripts",
             "bytes_calls": {"recording.media": {"bind": {"meeting_id": "vexa_id"}, "value": "media_file_id"}}}


# ── What each new account gets ────────────────────────────────────────────────────────────────────────────────────────────
class NewMeetings(Declaration):
    key = "account.new:meetings"
    value = {"body": {"kind": "Collection", "name": "Meetings", "shape": "Collection/1"},
             "rights": [{"group": "@seed:meetings:group", "kind": "change"}]}


class NewTranscripts(Declaration):
    key = "account.new:transcripts"
    value = {"body": {"kind": "Collection", "name": "Transcripts", "shape": "Collection/1"},
             "rights": [{"group": "@seed:meetings:group", "kind": "change"}]}


class NewAccounts(Declaration):
    """where the person's VexaUser record is filed"""
    key = "account.new:accounts"
    value = {"body": {"kind": "Collection", "name": "Accounts", "shape": "Collection/1"},
             "rights": [{"group": "@seed:base:service-accounts-group", "kind": "change"}]}


class WritersSeeAccounts(Declaration):
    """the writers read a person's VexaUser record to file their calls"""
    key = "account.right:accounts:@seed:meetings:group"
    value = {"kind": "see"}


# ── The operator's connect page and the health sensor ─────────────────────────────────────────────────────────────────────
class ConnectMeetings(Declaration):
    key = "connect:meetings"
    value = {"do": "hook", "scheme": "vexa", "label": "Vexa meetings", "title": "Connect Vexa meetings",
             "text": "Make the webhook that receives what Vexa meeting-api says of each call: its start, its end, a bot that failed.",
             "page": {"h1": "Vexa meetings webhook", "lead": "Keep this page open.",
                      "after": "Copy the secret into the terminal prompt, then close this page."}}


class HookList(Declaration):
    key = "sensor:hook-list"
    value = True
