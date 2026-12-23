"""Header names two services must spell the same way, where no contract folder of this library holds them."""

#: A caller of `/internal/validate` sets this to `ACCEPTS_DELEGATION_VALUE` to say that it reads the
#: `delegation` field (identity.v1). The gateway never forwards an `x-vexa-internal-` header from a client.
ACCEPTS_DELEGATION_HEADER = "x-vexa-internal-accepts-delegation"
ACCEPTS_DELEGATION_VALUE = "1"

#: The one-use ticket that opens the live view of a bot-account sign-in. Never logged.
VIEW_TICKET_HEADER = "x-vexa-view-ticket"
