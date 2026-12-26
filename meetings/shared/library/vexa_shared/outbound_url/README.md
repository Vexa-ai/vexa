# outbound_url

May this service fetch a URL a person gave it: a webhook, a calendar feed, a picture, a speech-to-text endpoint.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `addresses.py` | which address a socket would reach, and which are refused |
| `allowance.py` | the one exception, which only an operator can make |
| `check.py` | the check of a URL, and the checked URL it gives back |
| `lookup.py` | the lookup of a name beside the caller, with a limit on the wait |
| `transport.py` | httpx transports that check and pin every request |

Three rules, applied together:

1. **An address is checked as what it reaches.** An IPv6 address can carry an IPv4 one (mapped, compatible,
   translated, 6to4, Teredo, NAT64, ISATAP); both are checked. A number a resolver reads as IPv4 is that address.
2. **The refused networks are listed**, not asked of `ipaddress`, whose answer differs between Python releases.
3. **The connection goes to the checked address.** The transports resolve, check and dial in one step, on every
   request, redirects included, with the original Host header and TLS name.

A name that can only be inside this deployment is refused before any lookup: `localhost`, a cloud metadata
name, a name with no dot.

The rows it is tested on are the ones of the contract `outbound-url.v1`; the bot's guard, in TypeScript, is held
to the same rows.
