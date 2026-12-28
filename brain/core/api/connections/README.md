# connections

A person's connections to other services, such as their mail or calendar.

## Why it is here

An automation is useful when it can reach a person's calendar, and dangerous when it holds the key. So the core never holds one: it asks
the [Broker](../../../broker/README.md), in that person's name.

## How it works

```
a tool or a run ──> calls.py: whose connection ──> broker.py: signed ──> the Broker judges, and calls ──> the service
```

A person's own key goes round the core:

```
/api/connections/own/<record>         a signed ticket: this person, this record, once, five minutes
/panel/connect/key?ticket=...         the Broker's own page; the key is typed there
/api/connections/own/<record>/done    back: a fact the Broker wrote on the record says whether a key was kept, and for whom
```

For example, an automation needs tomorrow's events. It names the person, their permission and the call `events`. The core signs exactly
that; the Broker checks the signature and the permission, asks the calendar, and gives back the events.

## The tree

```
connections/
  README.md         this page
  needs_above.py          What this folder asks of the folders above it
  assertion.py      The signed statement every request to the credential broker carries: signed and checked here, in one place
  broker_sight.py   The broker's sight of a person's record for a connect, and its taking back when the connect fails
  broker.py         The signed calls to the credential broker, and the door records a person's use of a connection leaves
  streamed_file.py          A call whose answer is a file, passed on as it arrives
  calls.py          A call to a person's service: whose connection it is, whether it may be used, and the call
  declared_accounts.py  What a new account gets: the account.new declarations, written for every Person
  feed.py           One open feed per connection and node: the first reader opens it at the broker, later readers join it
  grant_sight.py    While a Grant is live, its holder sees what it is a Grant on
  grants.py         A person's Grant: what is declared, the one way it is written, and the tests a call holds it to
  hooks.py          What a service sends by itself: the check of what came, and who writes it
  key_form.py       The key form of the connect page: the uses, the spending limit, and the save
  calls.py          The forms of a connection's, a press's and a call's name, and of an id in a path
  own_apps.py       A service a person connects with their own OAuth app: the page, and the provider's return
  own_keys.py       A record whose service a person reaches with their own key, and the page for both kinds of connection
  connect_page.py          The connect page's frame and the refusal page, every caller's text escaped
  own_services.py   A person's own service, reached through the broker: a declared call, a stream or bytes, inside its limits
  connect_page.py          The connect page: consent, the provider's callback, and the answer that files or refuses a grant
  reader.py         Who reads or owns a connection, what a list shows, and what a person picked in it
  connect_checks.py   The checks on a press and its answer: names, numbers, targets and the posted form
  __init__.py       the folder is a package
```

## What always holds

- One address, one envelope, one key of the core's own with its post-quantum pair. The envelope says by which way the request came: a
  person, their agent, an automation, or the core itself ([what the Broker checks](../../../broker/README.md)).
- Whether a permission holds, and whether a request has the right shape, is the Broker's to judge. The core does not judge it a second time.
- One id, `X-Request-Id`, names the same request in the core's log and in the Broker's.
- The Broker is asked once. Whether to ask again is the caller's choice.

## Run and check it alone

From the folder `brain/`:

```
python3 core/tests/api/run.py connections/      # no database
```

## The doors

What the connection doors add to the core, and nothing else (calls.py holds the table, DOORS):

```
What it adds to the core, and nothing else:
  * the doors under /api/connections (server/routes.py), each mapped to ONE broker route (DOORS below; anything else is 404):
      human role, the browser's sign-in session only (never a bearer token; a write needs this site's Origin, as at sign-in). An open
      person's session gets in only to their own connections (the first five) and their own Grant's connect; the rest is the allow-list's:
        GET  /api/connections                      -> GET  /api/connections
        POST /api/connections/setup                -> POST /api/setup                       (a provider a declared press names)
        POST /api/connections/<cid>/authorize      -> POST /api/connections/<cid>/authorize (answers the provider's consent URL)
        POST /api/connections/<cid>/disconnect     -> POST /api/connections/<cid>/disconnect
        POST /api/connections/<cid>/delete         -> POST /api/connections/<cid>/delete
        GET  /api/connections/grants               -> GET  /api/sensor-grants
        POST /api/connections/grants               -> POST /api/sensor-grants               (the person lets their sensors read)
        POST /api/connections/grants/<gid>/revoke  -> POST /api/sensor-grants/<gid>/revoke
        POST /api/connections/hooks                -> POST /api/hooks          (a webhook the person receives at /hooks/<hook_id>;
             the scheme is the broker's; the signing secret goes to the broker's store and never comes back, except a secret the
             broker generated, answered once)
        POST /api/connections/hooks/<hid>/revoke   -> POST /api/hooks/<hid>/revoke
        POST /api/connections/broker-grants/<grant id>/connect -> POST /api/broker-grants/<grant id>/authorize (a
             Grant's sign-in, started by the person's press; the provider's screen is required)
      a GROUP's hook (automations run as a group's members and cannot sign in; no person-owned
      hooks): the same two doors and hook-events, with {"owner": <a Group node id>} in the body. "owner" is taken out of the body
      before it is forwarded; without it every door is the person's own.
        make: only an OPERATOR'S Group (kind Group, its current revision written by a member of the operator's group: a group a person
          made or re-kinded themselves never qualifies, so nobody multiplies the per-person cap or makes a hook from a token through a
          group of their own), by the operator or a holder of live change on it. From the sign-in
          session only (this site's Origin; its own agent claim, context.BROWSER_CLAIM), as a person's own hook: never a bearer token,
          with an agent claim or without one (the broker's human role is a person's hand in
          the browser, not code with nobody in the loop). Each hook made is recorded on the group as a fact by its maker (source
          "connections", {"kind": "group-hook", "hook_id"}); a hook that cannot be recorded is revoked at once and the make refused.
        revoke: the operator or a holder of live change on that node, whatever its kind is by then (a re-kinded group's hooks are
          never stranded); a token with any agent claim may revoke too (revoking only narrows, as at the broker).
        read (hook-events): the group's members (closure kind 1); owner = the caller itself reads its own hooks;
          any other owner is refused.
      The broker sees the group as the actor "group:<id>", a namespace no person's id is in (person ids are bare uuids), so the
      broker's 20-hook cap counts per group and a group's door never reaches a person's hooks, nor a person's door a group's.
      Only operator Groups ever get a hook in that namespace, so the read needs membership alone. The secret is made or set as for
      a person's hook and answered only to the caller; a broker refusal of the body (422) is answered in fixed words, never echoed.
      Erase (hooks.erase_hooks, before core_erase_self): every group hook the erase would leave live is revoked first, from those
      records: the hooks the erased person made, and every hook of each group the erase removes (one the person alone holds
      lasting change on); a revoke the broker does not confirm refuses the erase, nothing erased.
        GET  /api/connections/<name>/connect       -> a press declared on "all" (connect:<name>):
             do "setup": POST /api/setup for its provider, POST .../authorize, then 302 to the provider's consent: the person's ONE click;
             do "hook": POST /api/hooks with its label and scheme, then the declared page shows the hook's URL and secret ONCE.
             The core names no provider, label or page: they are the declaring package's data (a link, nothing else needed). A GET that
             writes, so it runs only for a top-level navigation the person made on this origin (Sec-Fetch-Mode navigate, Dest document,
             Site same-origin, User ?1; no prefetch or prerender); any other navigation gets this origin's page with one Connect press
             (press.confirm), and writes nothing; the provider's consent must prompt: SameSite=Strict alone would let any sibling-domain page
             send a signed-in person here. After the consent the callback also issues the sensor grant (for the Limits record's
             grant_days), so the brain may read what was just connected for it; any other consent is not granted by itself.
      sensors role, any caller of the core but an open person (bearer token or session), for the CALLER's own data only:
        POST /api/connections/<sensor>             -> POST /api/internal/sensor/<sensor> (owner := the caller: its own data only;
             a sensor the operator declared; hook-events: its own hooks' verified events after a cursor)
    The sensors read still needs the person's live grant at the broker: the sensors key alone reads nobody.
  * The provider's redirect after a connection consent: GET /api/auth/callback/google with a broker state (`vxc_` prefix) goes to
    press.callback instead of the sign-in. It is bound to the browser that started it by a Lax cookie press.bind set at
    authorize (sealed: the person, their session id, the state's sha256, the time; 600 s, one use), then forwarded to the broker
    as that person; the broker checks the same person and session it recorded at authorize.
  * sign-in's part (new_account.account_nodes writes, as the person): what a new account gets (declared_accounts.entries: the declarations),
    the person's Grant (grants.first_grant), and right after sign-in the Grant's connect (grants.sign_in_next), the one
    connect that may skip the provider's screen, only when the provider is asked for identity alone. Its return admits an open person.
Every assertion's actor is the caller's identity id and its session the sign-in session id (sensors: "core"). Keys: the broker's
human and sensors role keys (BRAIN_BROKER_HUMAN_KEY_FILE, BRAIN_BROKER_SENSORS_KEY_FILE), and the server presses' key
(BRAIN_BROKER_PRESS_KEY_FILE, optional: the role the operator's declaration names; connect_checks.py), read once at start; the signer is
the contract's code with one role more (assertion.py says which and why). Off (BRAIN_BROKER unset): none of these doors is served, and
their paths are answered as any other path. Nothing here logs a code, state, token or body.
```
