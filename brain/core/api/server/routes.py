"""Every route of the API and of each origin, in one table."""

import re
from collections import namedtuple

from core.api.test_doors import doors as test_doors   # the one live import of the test doors: their routes and their hour

# ---- the served doors: ONE table per origin ------------------------------------------------------------------------------
# H._route and W.route dispatch from these rows and from nothing else. shared/checks/gates/seal reads them (with the generic tools, the
# operations, the signed acts and AUTH) and compares them, both ways, with the sealed contract shared/contracts/api.v1: a row that is
# neither in the contract nor in its NOT-IN-CONTRACT.json fails the gate, and so does a contract entry that no row serves. A Route is
# matched in order on the path: exact (any of paths), prefix (paths[0]) or version (the pattern paths[0]); its `run` is a method
# (m, p, q). `code` names what else the row runs; its source is pinned for rows outside the contract (a new branch inside them moves the pin).
ALLM = ("GET", "POST", "PUT", "DELETE")       # every method answered (OPTIONS: do_OPTIONS; any other: 501, send_error)
Route = namedtuple("Route", "methods match paths run code")
ROUTES = (                                     # the main origin (H), before /v1
    Route(ALLM, "exact", ("/healthz",), "at_healthz", ()),
    Route(ALLM, "exact", ("/readyz",), "at_readyz", ("server.ready.readyz",)),
    Route(ALLM, "exact", ("/panel/approve", "/api/auth/instance", "/api/auth/pair/start", "/api/auth/pair/wait", "/api/auth/pair/look",
                          "/api/auth/pair/approve"), "pair", ("signin.pair_pages.pair_answer", "signin.pair.pair_start", "signin.pair.pair_wait", "signin.pair.pair_look",
                          "signin.pair.pair_approve", "signin.pair_pages.pair_html", "signin.pair.pair_approver", "signin.attach.attach_proof", "signin.attach.attach_start",
                          "signin.attach.attach_seen", "signin.attach.attach_bind", "signin.credentials.credential_of", "signin.pair._pair_route", "H.shell", "H.at_api")),
    Route(ALLM, "exact", ("/panel", "/app"), "shell", ("records.settings.declared",)),
    Route(ALLM, "prefix", ("/panel/connect/",), "own_page", ("connections.own_keys.page", "connections.own_keys._scope", "connections.own_keys._scope_result", "connections.broker_sight.sees", "connections.key_form.form", "connections.own_keys.record", "connections.own_keys.teams", "connections.connect_page.doc",
          "connections.calls.door_session", "connections.calls.call", "connections.own_keys._door_sign_in", "connections.own_keys._door_session", "connections.key_form.door_key",
          "connections.key_form.door_save", "H.shell")),
    Route(ALLM, "prefix", ("/panel/",), "shell", ("records.settings.declared",)),
    Route(ALLM, "prefix", ("/dev/",), "dev", ("signin.session.DEV_SIGNIN",)),
    Route(ALLM, "exact", ("/mcp",), "mcp", ()),
    Route(ALLM, "exact", ("/mcp/",), "mcp", ()),   # a row of its own, so the guard's id of the door stays h:mcp
    Route(("GET",), "exact", ("/ops/counters",), "at_ops", ("server.counters.serve",)),
    Route(ALLM, "exact", ("/api/auth/providers", "/api/auth/signin/google", "/api/auth/callback/google", "/api/auth/callback/own", "/api/auth/signout",
                              "/api/auth/delete", "/api/auth/delete/cancel", "/api/auth/link"), "auth",
          ("signin.session.answer", "signin.round_trip.start", "signin.round_trip.callback", "signin.round_trip.exchange", "signin.admit.admitted", "signin.admit.person_of", "signin.sealed_values.safe_callback",
           "signin.attach.attach_back", "signin.credentials.credential_of", "signin.credentials.unused",
           "signin.round_trip.cookie", "signin.session.strict", "signin.link.redeem", "signin.round_trip.own_delete_door", "H.at_api", "signin.new_account.provider_person", "oauth.auth.is_mine", "oauth.auth.callback", "connections.calls.is_connect", "connections.connect_page.callback", "connections.own_apps.callback")),
    Route(ALLM, "exact", ("/api/auth/test/new", "/api/auth/test/switch", "/api/auth/test/back", "/api/auth/test/enter", "/api/auth/test/delete"), "auth_test",
          ("signin.session.refused", "signin.session.same_site_write", "test_doors.accounts_for_tests.test_door", "test_doors.accounts_for_tests.test_redeem", "test_doors.accounts_for_tests.test_delete", "H.at_api")),
    Route(ALLM, "prefix", ("/api/auth/signin/",), "auth_added", ("signin.config.added_path", "signin.session.answer", "signin.round_trip.start", "signin.config.every", "signin.config.doors",
          "signin.provider.added", "signin.provider._entry", "H.at_api")),
    Route(ALLM, "prefix", ("/api/auth/callback/",), "auth_added", ("signin.config.added_path", "signin.session.answer", "signin.round_trip.callback", "signin.round_trip.exchange", "signin.config.every",
          "signin.config.through", "signin.config.doors", "signin.config.issuer_of", "signin.admit.open_id", "H.at_api")),
    Route(("GET",), "exact", ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-authorization-server",
          "/.well-known/oauth-authorization-server/api/oauth", "/.well-known/openid-configuration/api/oauth"), "oauth_root",
          ("oauth.auth.well_known", "oauth.auth.prm", "oauth.auth.asm", "H.at_root")),
    Route(ALLM, "prefix", ("/api/oauth/",), "oauth", ("oauth.auth.answer", "oauth.auth.authorize", "oauth.auth.token", "oauth.auth.register",
          "oauth.clients.client_of", "oauth.clients.redirect_ok", "oauth.tokens.pkce_ok", "oauth.tokens.person_ok", "oauth.tokens.unseal", "oauth.auth.tokens",
          "oauth.auth.revoke", "oauth.clients.cimd", "oauth.clients.is_cimd", "oauth.clients.public", "oauth.clients.pinned_get", "oauth.clients.registered", "H.at_api")),
    Route(ALLM, "exact", ("/api/connections",), "connect", ("connections.connect_page.answer", "connections.calls.door_of", "connections.calls.call", "H.at_api")),
    Route(ALLM, "prefix", ("/api/connections/",), "connect", ("connections.connect_page.answer", "connections.calls.door_of", "connections.calls.call",
          "connections.calls.state_of", "connections.calls.the_session", "connections.connect_page.connect", "connections.connect_page.consent", "connections.connect_page.gate",
          "connections.hooks.hook", "connections.connect_page.presses", "connections.connect_page.confirm", "connections.hooks.group_hook", "connections.connect_page.may_own",
          "connections.hooks.member_of", "connections.reader.door", "connections.reader.door_settings", "connections.reader.node_owner", "connections.reader.door_body",
          "connections.feed.feed_join", "connections.calls.door_session", "connections.own_services.own_door", "connections.own_services.own_settings", "connections.own_services.own_stream",
          "connections.own_services.own_bytes", "connections.connect_page._answer_doors", "connections.connect_page._session_press", "H.at_api")),
    Route(ALLM, "prefix", ("/press/",), "server_press", ("connections.connect_checks.press", "connections.connect_checks.server_presses", "connections.connect_checks.presser",
          "connections.connect_checks.press_token", "connections.connect_checks.press_form", "connections.connect_checks.target_of", "connections.connect_checks.request_of", "connections.connect_checks.answered",
          "connections.connect_checks.pressed", "connections.connect_checks.shown", "connections.connect_checks.form_csp", "connections.calls.call", "H.at_root")),
    Route(ALLM, "prefix", ("/api/",), "at_api", ("pages.web_paths.web_route",)),
)
ROOT = Route(ALLM, "else", ("/",), "at_root", ("H.root_answer", "H.shell_map", "H.by_path", "pages.web_paths.web_target", "records.settings.declared", "pages.web_paths.one_segment"))   # any other unversioned path
WROUTES = (   # the webapp's origin (W, WEBAPP_PORT)
    Route(ALLM, "exact", ("/panel", "/app", "/mcp"), "to_main", ()),
    Route(ALLM, "version", (r"^/v\d+(/|$)",), "to_main", ()),
    Route(ALLM, "prefix", ("/dev/",), "webdev", ("W.host", "pages.web_paths.web_host", "records.settings.declared")),
    Route(ALLM, "exact", ("/.well-known/vexa-host",), "host_ask", ("pages.web_paths.web_host", "records.settings.declared")),
    Route(ALLM, "prefix", ("/api/",), "web_api", ("pages.web_paths.web_route", "W.web_caller", "W.web_token", "W.host", "pages.web_paths.web_host", "records.settings.declared")),
)
WROOT = Route(ALLM, "else", ("/",), "web_get", ("W.web_path", "W.host", "pages.web_paths.web_target", "records.settings.declared", "pages.web_paths.web_host", "pages.web_paths.host_target", "pages.web_paths.host_bytes"))
CROUTES = (                                    # the confirm origin (C, CONFIRM_ORIGIN): nothing else is served there
    Route(("GET",), "prefix", ("/r/",), "c_view", ("signin.confirm.at_view", "signin.confirm.read", "signin.confirm.answer_of", "signin.confirm.view", "signin.confirm.label_of",
          "signin.confirm.bound", "signin.confirm.session_caller")),
    Route(("POST",), "exact", ("/v1/confirm",), "c_confirm", ("signin.confirm.at_confirm", "signin.confirm.press", "signin.confirm.form_of", "signin.confirm.same_origin_post",
          "signin.confirm.read", "signin.confirm.answer_of", "signin.confirm.bound", "signin.confirm.label_of", "signin.confirm.session_caller")),
    Route(ALLM, "exact", ("/api/auth/signin/google", "/api/auth/callback/google", "/api/auth/signout"), "c_auth",
          ("signin.confirm.at_auth", "signin.confirm.same_origin_post", "signin.round_trip.start", "signin.round_trip.callback", "signin.new_account.provider_person", "signin.round_trip.exchange")),
)
CROOT = Route(ALLM, "else", ("/",), "c_none", ("signin.confirm.at_none",))

# A Door is a row under /v1: matched on the first segment (call), the method and the number of segments (arity; None: any, the
# rest ignored). auth: none (no token read), optional (a token if sent, else "all"), required (401 without one; checked before
# the row runs), connector (required, and the MCP connector's token counts too) or session (the sign-in cookie only, from
# this site itself: H.own_site, then 401 without one). `doors` are the requests the row is for ("METHOD path"); query, body and out name
# the fields (a trailing ? = may be absent); status is the answer on success.
Door = namedtuple("Door", "name call methods arity auth run doors query body out status")
V1 = (
    Door("health", "health", ALLM, None, "none", "v_health", ("GET /v1/health",), (), (), ("ok", "version", "operator"), (200,)),
    Door("get-bytes", "bytes", ("GET",), (2,), "optional", "v_get_bytes", ("GET /v1/bytes/{id}",), (), (), ("<bytes>",), (200,)),
    Door("whoami", "whoami", ("GET",), (1,), "required", "v_whoami", ("GET /v1/whoami",), ("ended?", "space?"), (), ("caller", "node", "groups", "space", "elevated", "session_tools"), (200,)),
    Door("test-account-new", "test-account", ("POST",), (1,), "connector", "v_test_new", ("POST /v1/test-account",), (), ("person?", "request_id?", "expect?"),
         ("person", "token", "expires", "replayed?"), (201,)),
    Door("test-account-enter", "test-account", ("POST",), (3,), "connector", "v_test_enter", ("POST /v1/test-account/{id}/enter",), (), ("request_id?", "expect?"),
         ("person", "url", "expires"), (200,)),
    Door("test-accounts", "test-accounts", ("GET",), (1,), "connector", "v_test_list", ("GET /v1/test-accounts",), (), (), ("accounts",), (200,)),
    Door("get-node", "node", ("GET",), (2,), "required", "v_get_node", ("GET /v1/node/{id}",),
         ("facts_limit?", "facts_before?", "fact_kinds?", "links_limit?", "link_kind?", "links_after?", "ends?", "ends_kinds?", "last_fact_kinds?",
          "links_ended?", "grants_via?", "grants_ended?", "grants_limit?", "grants_after?", "include?", "fields?", "body_from?", "max_bytes?", "ended?"), (),
         ("id", "body?", "rev", "by", "at", "can_change", "facts?", "links?", "grants?", "grants_hidden?", "meter?", "filed_in?", "vouched", "facts_next?",
          "links_next?", "grants_next?", "body_next?", "fields_bytes?", "left_out?", "ended?", "now?"), (200,)),
    Door("node-now", "node", ("PUT",), (3,), "required", "v_node_now", ("PUT /v1/node/{id}/now",), (), ("pinned?", "checked?", "holds_until?", "replaced_by?", "request_id?", "dry_run?", "expect?"),
         ("id", "now"), (200,)),
    Door("get-revision", "node", ("GET",), (4,), "required", "v_get_revision", ("GET /v1/node/{id}/rev/{rev}",), (), (),
         ("id", "rev", "body", "sha256"), (200,)),
    Door("get-nodes", "nodes", ("GET",), (1,), "required", "v_get_nodes", ("GET /v1/nodes",),
         ("ids?", "key?", "of?", "space?", "facts_limit?", "facts_before?", "fact_kinds?", "links_limit?", "link_kind?", "links_after?", "ends?",
          "ends_kinds?", "last_fact_kinds?", "links_ended?", "grants_via?", "grants_ended?", "grants_limit?", "grants_after?", "include?", "fields?",
          "max_bytes?", "ended?"), (), ("nodes", "missing", "unread?", "ended?"), (200,)),
    Door("put-node", "node", ("POST",), (1,), "required", "v_put_node", ("POST /v1/node",), (), ("body", "key?", "id?", "as?", "request_id?", "dry_run?", "expect?"),
         ("id", "rev", "existing?", "replayed?", "dry_run?"), (201, 200)),
    Door("edit-node", "node", ("PUT",), (2,), "required", "v_edit_node", ("PUT /v1/node/{id}",), (), ("body?", "rev", "set?", "unset?", "patch?", "request_id?", "dry_run?", "expect?"),
         ("id", "rev", "replayed?", "dry_run?"), (200,)),
    Door("put-link", "link", ("POST",), None, "required", "v_link", ("POST /v1/link",), (), ("src", "dst", "kind", "until?", "at?", "request_id?", "dry_run?", "expect?"),
         ("src", "dst", "kind", "replayed?", "dry_run?"), (201, 200)),
    Door("end-link", "link", ("DELETE",), None, "required", "v_unlink", ("DELETE /v1/link",), (), ("src", "dst", "kind", "request_id?", "dry_run?", "expect?"),
         ("ended", "replayed?", "dry_run?"), (200,)),
    Door("add-fact", "fact", ("POST",), None, "required", "v_fact", ("POST /v1/fact",), (), ("node", "body", "source", "request_id?", "dry_run?", "expect?"),
         ("node", "id", "replayed?", "dry_run?"), (201, 200)),
    Door("batch", "batch", ("POST",), None, "required", "v_batch", ("POST /v1/batch",), (), ("ops", "request_id?", "dry_run?", "expect?"), ("results",), (200,)),
    Door("apply", "apply", ("POST",), (1,), "required", "v_apply", ("POST /v1/apply",), (), ("releases", "dry_run?", "digest?", "only?", "at?", "request_id?", "expect?"),
         ("changes", "access", "fit", "marked", "in_the_way", "digest", "replayed?", "dry_run?"), (200,)),
    Door("tool", "tool", ("POST",), (1,), "session", "v_tool", ("POST /v1/tool",), (), ("name", "args?", "attest?", "expect?"), ("content", "structuredContent", "isError"), (200,)),
    Door("count", "count", ("GET",), None, "required", "v_count", ("GET /v1/count",), ("node", "kind", "dir?", "ended?"), (), ("node", "kind", "dir", "count"), (200,)),
    Door("put-bytes", "bytes", ("PUT", "POST"), (2,), "required", "v_put_bytes", ("PUT /v1/bytes/{id}", "POST /v1/bytes/{id}"), (),
         ("content", "content_type?", "rev", "request_id?", "dry_run?", "expect?"), ("id", "rev", "size", "sha256", "replayed?", "dry_run?"), (200,)),
    Door("put-bytes", "bytes", ("PUT", "POST"), None, "required", "v_put_bytes", ("POST /v1/bytes", "PUT /v1/bytes"), (),
         ("content", "content_type?", "request_id?", "dry_run?", "expect?"), ("id", "rev", "size", "sha256", "replayed?", "dry_run?"), (201, 200)),
    Door("find", "find", ("GET",), None, "required", "v_find", ("GET /v1/find",),
         ("kind?", "q?", "where?", "in?", "at?", "held_by?", "held?", "order?", "desc?", "lim?", "cursor?", "max_bytes?",
          "body_bytes?", "fields?", "ended?"), (), ("results", "cursor?", "left_out?"), (200,)),
    Door("search", "search", ("GET",), None, "required", "v_search", ("GET /v1/search",), ("q", "lim?", "cursor?", "max_bytes?", "ended?"), (), ("q", "results", "cursor?", "left_out?"), (200,)),
    Door("walk", "walk", ("GET",), None, "required", "v_walk", ("GET /v1/walk",), ("node", "kind", "dir?", "depth?", "lim?", "cap?", "cursor?", "order?", "type?", "ended?"), (),
         ("node", "kind", "dir", "results", "type?", "order?", "cursor?"), (200,)),
    Door("sum", "sum", ("GET",), None, "required", "v_sum", ("GET /v1/sum",), ("node", "kind", "field", "group", "dir?", "of?"), (),
         ("node", "kind", "dir", "field", "group", "of?", "sum", "counted", "skipped"), (200,)),
    Door("tally", "tally", ("GET",), None, "required", "v_tally", ("GET /v1/tally",), ("kind?", "where?", "time?", "bucket?", "within?", "before?", "split?", "of?", "agg?", "by?",
         "group_by?", "count_where?"), (),
         ("buckets", "scanned", "partial", "skipped?"), (200,)),
    Door("stream", "stream", ("GET",), None, "required", "v_stream", ("GET /v1/stream",), ("cursor?", "nodes?", "wait?", "lim?"), (), ("events", "cursor"), (200,)),
    Door("claim", "claim", ("POST",), None, "required", "v_claim", ("POST /v1/claim",), (), ("queue", "seconds?", "request_id?", "dry_run?", "expect?"),
         ("item", "lease", "until", "body", "rev", "replayed?", "dry_run?"), (200, 204)),
    Door("done", "done", ("POST",), None, "required", "v_done", ("POST /v1/done",), (), ("item", "lease", "result?", "request_id?", "dry_run?", "expect?"),
         ("item", "done", "replayed?", "dry_run?"), (200,)),
    Door("setting", "setting", ("POST",), None, "required", "v_setting", ("POST /v1/setting",), (), ("key", "value", "reason?", "request_id?", "dry_run?", "expect?"),
         ("key", "value?", "before?", "after?", "effect_s?", "replayed?", "dry_run?"), (200,)),
    Door("setting-get", "setting", ("GET",), None, "required", "v_setting_get", ("GET /v1/setting",), ("key",), (), ("key", "value", "default", "missing?"), (200,)),
    Door("who", "who", ("GET",), None, "required", "v_who", ("GET /v1/who",), ("person", "email?"), (), ("is_operator", "in_operator_group", "email_verified_matches"), (200,)),
    Door("who-attest", "who-attest", ("GET",), None, "required", "v_who_attest", ("GET /v1/who-attest",), ("email", "record", "ctx?"), (), ("statement", "exp"), (200,)),
    Door("who-verify", "who-verify", ("POST",), None, "required", "v_who_verify", ("POST /v1/who-verify",), (), ("statement", "record"), ("genuine", "person?", "email?", "ctx?"), (200,)),
    Door("sign", "sign", ("POST",), None, "required", "v_sign", ("POST /v1/sign",), (), ("content", "signer?", "sig?", "sig_pq?", "presses?", "request_id?", "dry_run?", "expect?"),
         ("signer?", "hash", "results?", "record?", "receipt?", "joined?", "person?", "group?", "signers?", "node?", "id?", "replayed?", "dry_run?"), (200,)),
    Door("erase", "erase", ("POST",), None, "required", "v_erase", ("POST /v1/erase",), (), ("content", "signer", "sig", "sig_pq?", "request_id?", "dry_run?", "expect?"),
         ("signer", "hash", "receipt", "replayed?", "dry_run?"), (200,)),
)
# the forms a caller may come in (the code that reads them is pinned: SEAL_PINS)
AUTH = (("bearer", "Authorization: Bearer <b64url payload>.<b64url Ed25519 signature>, payload {v, sub, exp, agent?}, checked with BRAIN_PUBKEY. "
                   "Form v2, when BRAIN_PQ_MODE is accept or require: <payload>.<Ed25519 signature>.<ML-DSA-65 signature>, same encoding as v1, "
                   "both signatures over the payload bytes (the ML-DSA one under the domain string brain/bearer/v2), payload {v: 2, kid, sub, exp, "
                   "agent?}, kid the first 8 bytes (hex) of sha256 of the ML-DSA public key's SubjectPublicKeyInfo, checked with BRAIN_PUBKEY_PQ; "
                   "each must verify"),
        ("none", "no token: the caller is «all»; only on a door whose auth is none or optional"),
        ("session", "Cookie __Host-brain-session (brain-session on loopback): HMAC-SHA256 seal of {g, p, e, hd, x, s}, set at the end of a "
                    "Google sign-in (GET /api/auth/callback/google); read only on /v1 doors whose auth is required and only with no "
                    "Authorization header; a write needs this site's Origin; carries the agent claim «browser»"),
        ("connector", "/mcp, and the /v1 doors whose auth is «connector»: Authorization: Bearer vxa.<HMAC-SHA256 seal of {p, e, hd, c, aud, x}>, "
                      "issued by POST /api/oauth/token (oauth/auth.py) after a Google sign-in; the person must still be admitted; carries the agent "
                      "claim «connector». A test token (POST /v1/test-account): the same form, sealed {p, m: t, w, n, o, aud, gi, x}, its "
                      "test person while the owner's credential o (its ids only) lives and neither is erased, 1 h at most"),
        ("confirm-session", "the confirm origin only (CONFIRM_ORIGIN; rows CROUTES): Cookie __Host-brain-confirm (brain-confirm on "
                            "loopback), an HMAC-SHA256 seal with a key derived for this origin from the sign-in key, set at the end of a Google "
                            "sign-in on that origin; read only there, never with an Authorization header; POST /v1/confirm also needs that "
                            "origin's Origin and Sec-Fetch-Site: same-origin; the one way a confirm record is written (core.via = 'confirm')"),
        ("press", "an act's signature: Ed25519 over the exact content with the signer's own key (BRAIN_PERSON_KEYS/<id>.pub). "
                  "Form v2, when BRAIN_PQ_MODE is accept or require: content {v: 2, ...} and sig_pq, ML-DSA-65 over the same text under the "
                  "domain string brain/press/v2 with the key BRAIN_PERSON_KEYS/<id>.mldsa65.pub, beside sig; each must verify, and a person "
                  "with that key file must send both"))
# the code every request passes through before a row runs; its source is pinned in the contract, so a door added past the tables
# (a new branch in a dispatcher, a new listener in main, a new token form) moves a pin and fails the gate
SEAL_PINS = ("H.route", "H._route", "H.do_OPTIONS", "H.send_error", "H.caller", "H.jbody", "H.mcp", "W.route", "W.do_OPTIONS",
             "server.routes.pick", "server.routes.door", "server.app.main", "request.caller_tokens.verify", "request.caller_tokens.check", "request.caller_tokens.agent_of", "mcp.endpoint.handle", "tools.call.call_tool", "records.signed.verify_press",
             "signin.session.session_caller", "signin.session.session", "signin.config.configure",
             "oauth.tokens.bearer_caller", "oauth.auth.configure", "connections.calls.configure",
             "C.route", "C.do_OPTIONS", "signin.confirm.configure", "signin.confirm.session_caller", "signin.confirm.same_origin_post",
             # helpers split out of the pinned door functions, pinned with them
             "connections.connect_checks.press_key", "connections.reader.reader_calls_ok", "connections.reader.door_refusal", "connections.reader.owner_node",
             "connections.reader.group_owners", "connections.feed.feed_get", "connections.feed.feed_right", "connections.hooks.hook_read",
             "connections.hooks.hook_write", "connections.connect_page.state_invalid", "connections.connect_page.state_reused", "connections.connect_page.grant_read",
             "connections.connect_checks.press_input", "connections.connect_page._answer_doors", "connections.hooks.answer_body", "connections.connect_page._session_press",
             "connections.hooks.sensor_actor", "connections.connect_checks.answered_ok", "connections.connect_page.press_ok", "connections.connect_checks.server_press_ok",
             "connections.connect_checks.server_number_ok", "connections.connect_checks.server_target_ok", "signin.confirm._check_origin", "signin.confirm._check_port",
             "signin.confirm._session_keys", "signin.confirm._read_bound", "signin.confirm._read_freed", "signin.confirm._view_info", "signin.confirm._view_state",
             "oauth.clients._cimd_addrs", "oauth.clients._cimd_doc", "oauth.auth._grant_code", "oauth.auth._grant_refresh", "connections.own_apps._callback_valid",
             "connections.own_apps._callback_used", "connections.own_apps._callback_failed", "connections.own_keys._door_sign_in", "connections.own_keys._door_session",
             "connections.key_form.door_key", "connections.key_form.door_save", "connections.own_keys._read_check", "connections.own_keys._read_signed", "signin.config.cfg_origin",
             "signin.config.cfg_lists", "signin.config.cfg_people", "signin.config.cfg_door", "signin.config.cfg_keys", "signin.config.cfg_open", "signin.config.cfg_added", "signin.session.signout", "signin.session.mode_live",
             "signin.round_trip.state_bad", "signin.round_trip.state_used", "signin.pair._pair_route", "signin.pair.pair_take", "signin.pair.pair_session",
             "test_doors.accounts_for_tests.redeem_link", "test_doors.accounts_for_tests.redeem_owner", "test_doors.accounts_for_tests.redeem_use")


def pick(rows, m, p):
    """the first row whose method and path match, or None"""
    for r in rows:
        if m in r.methods and (p in r.paths if r.match == "exact" else p.startswith(r.paths[0]) if r.match == "prefix"
                               else re.match(r.paths[0], p) is not None if r.match == "version" else True):
            return r
    return None


def door(m, call, parts, auths):
    """the first V1 row for this call, method and number of segments whose auth is one of auths, or None"""
    for d in V1:
        if d.call == call and m in d.methods and d.auth in auths and (d.arity is None or len(parts) in d.arity): return d
    return None
