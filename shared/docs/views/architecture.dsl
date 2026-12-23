# GENERATED from shared/docs/calm/architecture.calm.json — do not edit (pnpm arch:dsl --write)

system meetings  # capture → transcribe → record; owns the raw transcript
  service bot
  service desktop
  service meeting-api
  module buffer
  module capture-codec
  module gmeet-capture
  module gmeet-pipeline
  module jitsi-capture
  module join
  module mixed-capture-core
  module mixed-pipeline
  module no-image-backend
  module record-chunker
  module recording
  module remote-browser
  module teams-capture
  module whisper
  module zoom-capture
  contract acts.v1
  contract bot-hot.v1
  contract captured-signal.v1
  contract flagged-issue.v1
  contract invocation.v1
  contract lifecycle.v1
  contract service-authority.v1
  contract session-profile.v1
  contract transcription.v1
  contract transcription-language.v1
  contract transcript.v1
  contract webhook.v1
  service transcription
  data-asset segments-stream [writers: bot]
  data-asset tc-stream [writers: meeting-api]
  data-asset tc-mutable [writers: bot, meeting-api]
  data-asset bm-status [writers: meeting-api]
  data-asset u-meetings [writers: meeting-api]
  data-asset bot-commands [writers: meeting-api]
  database segments-table [writers: meeting-api]
  data-asset recording-blob [writers: bot, meeting-api]
  data-asset bot-hot-blob
  data-asset userdata-blob [writers: remote-browser, meeting-api]
  contract sdk-join.v1
  module zoom-sdk-capture
  contract sdk-capture.v1
  data-asset acl-bots-index [writers: meeting-api]
  data-asset meeting-bundle-file [writers: meeting-api]
  service credentials-broker
  contract credential-broker.v1
  data-asset credentials-store [writers: credentials-broker]
  data-asset va-chat [writers: meeting-api]
  data-asset redis-acl-users [writers: meeting-api]

system gateway-system  # the one public edge (api.v1, ws.v1)
  service conformance
  service gateway
  contract api.v1
  contract logevent.v1
  contract gateway-identity.v1
  contract subject-ticket.v1
  contract ws.v1
  contract routes.v1
  service mcp
  contract mcp.tools.v1

system identity  # access + audit; owns the durable DB
  service admin-api
  contract identity.v1
  contract signin.v1
  data-asset identity-db [writers: admin-api]
  contract delegation.v1
  data-asset signin-link-redeemed [writers: admin-api]

system runtime-system  # workload spawn (bot containers)
  contract runtime.v1
  contract schedule.v1
  service runtime

system deploy  # deployment + execution-target registry
  contract execution-targets.v1
  contract config.v1
  contract outbound-url.v1
  contract meeting-bundle.v1

system service-authority-system  # optional operator-owned admission and active-service authority; absent in stock OSS and never owns billing policy inside core
  service service-authority

system system-webhook-system  # optional operator-owned terminal-event consumer; absent in stock OSS and never selected from customer or meeting data
  service system-webhook

system platform  # shared infra backing the services
  service redis
  database postgres
  service object-store
  service livekit

system flows  # the reaction engine; owns the reaction row and its effect receipts
  module flows-engine
  module flows-defs
  module flows-steps
  module flows-schema
  module flows-timeline
  service flows-api
  service flows-worker
  data-asset flows-rows
  contract flows.v1

system crm  # ADR-0047: the optional CRM — the organisation's stable entities beside workspaces; owns the crm_* tables
  service crm-api
  contract crm.v1
  data-asset crm-records [writers: crm-api]

system signals  # transcript signals: a small company-chosen model listens to live sources (a meeting's verified transcript first) against the listening brief the meeting's agent wrote, and wakes the agent through the company's flow; owns the sig:* keys
  service signals-service
  contract signals.v1
  data-asset sig-annotations [writers: signals-service]
  data-asset signals-state [writers: signals-service]

system brain  # the state core: every record is a node with links and facts in PostgreSQL, under one access model; owns its own schema (brain/core/sql) and schema steps (brain/shared/deploy)
  service brain-api
  service brain-broker
  service brain-pkg
  data-asset brain-records
  contract brain-edge.v1
  contract guard.v1
  contract brain-api.v1
  contract brain-automation.v1
  contract brain-broker.v1
  contract brain-kind.v1
  contract brain-limits.v1
  contract brain-mapping.v1
  contract brain-predicate.v1
  contract brain-record.v1
  contract brain-sql.v1
  contract brain-toolstep.v1
  contract brain-worker.v1
  contract brain-credential-broker.v1
  contract brain-held-connections.v1

edges:
  bot -write-> segments-stream
  bot -write-> tc-mutable
  meeting-api -read-> segments-stream
  meeting-api -write-> tc-mutable
  meeting-api -write-> segments-table
  meeting-api -write-> tc-stream
  gateway -read-> tc-mutable
  bot -write-> recording-blob
  bot -read-> bot-hot-blob  # downloads the bundles its launch names, at the URLs meeting-api gives it, made by the deployment's source and only under the prefixes in its image; runs one only when its sha256 and signature check out, else the image's own code
  meeting-api -read-> bot-hot-blob  # reads rollout.json through the source the deployment provides (VEXA_BOT_HOT_SOURCE, bot_hot/port.py), and nothing in it unless its signature is by a key in VEXA_BOT_HOT_KEYS
  bot -read-> userdata-blob  # restore the stored session before launch, with the bots' read-only key pair (BOT_S3_*: Get + List on the userdata prefix and nothing else); the bot never writes the store — its rotated session goes back through meeting-api (bot-session-writeback)
  bot -req-> meeting-api  # an authenticated bot's rotated browser session, on clean teardown: session-profile.v1's route, PUT /internal/browser-session/{session_uid}, at the URL meeting-api names in the bot's invocation (invocation.v1 sessionWritebackUrl, sent only in authenticated mode; the bot derives none), with Authorization: Bearer <MeetingToken> (the invocation.v1 session token) admitted for exactly that session_uid, and only from the live authenticated bot — the newest session spawned on the deployment's identity, of the token's meeting, live or ended under 600 s; anything else is refused (401/403). Carrier: a session-profile.v1 WritebackBody {files: [{path, data (base64)}]} whose every path is one the contract's SessionProfile names, size-bounded per file and in total; remote-browser and meeting-api each read a verbatim copy of the contract
  meeting-api -write-> userdata-blob  # stores an admitted session write-back with meeting-api's own storage credentials (S3_*, else MINIO_*) at BOT_S3_ENDPOINT / BOT_S3_BUCKET under BOT_USERDATA_S3_PATH; the bots' key pair stays read-only
  remote-browser -write-> userdata-blob  # provisioning login uploads the confirmed signed-in session
  gateway -read-> recording-blob
  bot -call-> transcription  # audio -> first-party STT via TRANSCRIPTION_SERVICE_URL (transcription.v1)
  bot -read-> bot-commands  # SUBSCRIBE acts.v1 commands
  meeting-api -write-> bm-status  # PUBLISH status
  meeting-api -write-> u-meetings  # PUBLISH per-user status
  meeting-api -write-> bot-commands  # PUBLISH leave/reconfigure/chat_send
  meeting-api -write-> recording-blob  # S3 PUT stitched master
  meeting-api -write-> postgres
  meeting-api -write-> object-store
  meeting-api -write-> livekit  # creates a call's room with its transcription notice (Twirp room service)
  meeting-api -read-> transcription  # asks a deployment-owned STT backend which model it serves (GET /health -> model, cached 5 min) to answer GET /transcription/languages; a customer's own endpoint is never called
  bot -read-> livekit  # the call listener: joins hidden and subscribe-only, and transcribes every audio track each participant publishes, on that participant's channel
  admin-api -write-> object-store
  meeting-api -req-> runtime  # meeting-api drives the kernel with Authorization: Bearer RUNTIME_API_TOKEN (runtime.v1 CallerCredential): POST /workloads to spawn a bot, GET /workloads/{id} to read it and DELETE /workloads/{id} to tear it down; its RuntimeEvents come back signed on rt-ma
  meeting-api -req-> admin-api  # GET /internal/calendar-configs discovers secret-gated calendar connections for sync and disconnect cleanup
  meeting-api -req-> admin-api  # GET /internal/users/{id}/email (X-Internal-Secret) answers {id, email} for a reader of a shared meeting, asked only on the OWNER's access view (GET /meetings/{id}/access) for readers who redeemed before meeting-api kept a roster; meeting-api writes the address into that meeting's own data.share_viewers (one writer) and a failed lookup leaves the reader listed by id (collector/reader_directory.py)
  meeting-api -req-> admin-api  # GET /internal/users/{id}/memberships (X-Internal-Secret), read once per calendar sync run: a new occurrence of a calendar series inherits the series' workspace only while its owner still holds contributor or owner there (R1801-3); an unanswered lookup is 'may write nowhere' and the occurrence is created private (calendar_sync/runner.py, collector/reader_directory.py)
  meeting-api -req-> service-authority  # optional signed service-authority.v1 admit/continue decision; unset is explicit OSS allow-all, configured failure is closed
  meeting-api -req-> system-webhook  # optional signed terminal webhook.v1 delivery to a boot-frozen operator destination over HTTPS (plain HTTP only to a private target the operator opts into); customer webhook SSRF policy remains separate
  mcp -req-> gateway  # every MCP tool forwards the caller's own bearer (an API key or a delegation token) to the public REST surface; for a delegation token it also sends back the identity the gateway signed onto the /mcp request (X-Vexa-Internal-Mcp-Identity, gateway-identity.v1 re-entry), the only way a delegation token reaches a REST route
  gateway -req-> meeting-api  # proxy /bots /transcripts /meetings /recordings and per-calendar sync — and, on the service door, the flows tier's allow-listed meetings calls with the subject's identity signed here (scopes bot+tx)
  gateway -req-> mcp  # proxy /mcp — the ONE assembled MCP server for every bearer, a person's key or a delegation token; POST buffered, GET relayed unbuffered (SSE stream)
  gateway -req-> admin-api  # POST /internal/validate (authz oracle) plus user calendar connection CRUD — and, on the service door, the flows tier's allow-listed identity calls (address and id, ensure a person, settings, is-admin, a room's principal, a bearer's validation, the subject's identity the door signs for meetings calls)
  gateway -read-> bm-status  # WS fan-out
  gateway -read-> u-meetings  # WS auto-subscribe
  gateway -read-> va-chat  # WS fan-out
  meeting-api -write-> va-chat  # PUBLISH a ws.v1 chat_message per stored chat segment (collector/ingest.py)
  admin-api -write-> identity-db
  admin-api -write-> postgres
  dashboard -req-> gateway  # every REST call of the dashboard's server and pages, via gateway
  dashboard -req-> gateway  # dashboard → gateway /ws (live transcript view)
  slim -req-> gateway  # Python client; REST via gateway
  extension -req-> gateway  # browser extension client; live WS via gateway
  flows-worker -write-> flows-rows
  flows-api -write-> flows-rows  # the second writer, recorded because it is real: POST /events admits a fact in the API process (flows_integrations/flows_api.py → flows.admit → INSERT INTO reaction) and the registry writes flow_version there too. The chart carried only flows-worker, so the one shared carrier in this domain read as single-writer
  flows-api -read-> flows-rows
  flows-worker -req-> gateway  # every call a flow step makes into another domain goes through the gateway's SERVICE DOOR (meetings/gateway/src/gateway/service_door.py, port 8002, never published) with the flows tier's one credential VEXA_FLOWS_SERVICE_KEY; flows-api's identity, timeline and mail-admin calls take the same door. The door forwards only its fixed allow-list (FLOWS_OUTBOUND): admin-api and crm-api over the internal tier with the named subject, meeting-api with the subject's identity signed by the gateway (scopes bot+tx); anything else is a 403 at the door. A call made for a person (transcript.read, bot.dispatch, room.bills_to) also carries the subject tickets of the fact or routine that caused it (X-Vexa-Subject-Ticket, subject-ticket.v1), signed by that fact's producer; the door verifies them under the producers' public keys and refuses the call (403 subject_ticket_required / subject_ticket_refused) unless one names that subject, class and meeting. flows holds no INTERNAL_API_SECRET and no admin key, and a domain never knows flows exists
  meeting-api -req-> credentials-broker  # meeting-api to the credential broker, signed role assertions (credential-broker.v1): it stores, lists and removes a person's bot accounts and leases one account to one bot session
  credentials-broker -req-> credentials-vault
  credentials-broker -write-> credentials-store
  bot -req-> meeting-api  # the bot's calls back: every lifecycle.v1 event to POST /bots/internal/callback/lifecycle, the start-time bot-hot.v1 confirm of a launch that names a hot bundle to POST /bots/internal/hot/launch (which run to load now: the recorded one, the default's, or none), and every recording chunk to POST /internal/recordings/upload, each with Authorization: Bearer <MeetingToken> (invocation.v1 token), bound to the bot's own session; meeting-api refuses another session's token with 401. An authenticated bot's session write-back is the third call, on its own edge (bot-session-writeback)
  runtime -req-> meeting-api  # every RuntimeEvent for a bot workload to its callbackUrl, POST /runtime/callback, signed X-Runtime-Signature (runtime.v1 CallbackSignature, keyed from RUNTIME_API_TOKEN); meeting-api refuses an unsigned or forged callback with 401
  admin-api -write-> signin-link-redeemed  # SET NX with the link's own expiry (at most an hour) when a client redeems an emailed sign-in link; a write that cannot be made refuses the sign-in
  claude-plugin -req-> gateway  # the plugin's HTTP MCP server entry: Claude Code calls the gateway's /mcp with the person's Vexa API key; the plugin itself runs no code
  meeting-api -write-> redis-acl-users  # ACL SETUSER/DELUSER a bot's own user per session; restore after a Redis restart
  meeting-api -write-> acl-bots-index  # HSET/HDEL the bot users it defined
  mcp -req-> flows-api  # boot assembly: GET /.well-known/mcp-tools.json + /openapi.json — the flows domain's tools join the one MCP surface; its operator-keyed tools need the MCP to hold the key its admin_auth names
  mcp -req-> meeting-api  # boot assembly: GET /.well-known/mcp-tools.json + /openapi.json on the meetings domain's door; a 404 is a deployed domain that publishes no manifest, and contributes no tools
  mcp -req-> admin-api  # boot assembly: GET /.well-known/mcp-tools.json + /openapi.json on identity's door, always configured; a 404 is a domain that publishes no manifest, and contributes no tools
  meeting-api -write-> meeting-bundle-file  # GET /meetings/{meeting_id}/export — the owner's whole meeting as a meeting-bundle.v1 zip
  meeting-api -read-> meeting-bundle-file  # POST /meetings/import — validate a meeting-bundle.v1 zip (manifest, every hash, paths, sizes) and land it as a new meeting the importer owns
  crm-api -write-> postgres
  crm-api -req-> admin-api  # POST /internal/validate: who the caller is, their live workspace memberships narrowed to a worker's ceiling, and whether the turn is shared; GET /internal/users/{id}/org (only with personal_crm on): whether the caller is an individual served from their own org of one
  admin-api -req-> crm-api  # account delete: POST /internal/orgs/p-{id}/erase (internal secret) erases an individual account's personal CRM before identity removes the account (capability personal_crm_erase, CRM_API_URL)
  mcp -req-> crm-api  # boot assembly and tool calls: GET /.well-known/mcp-tools.json + /openapi.json, then the crm_*, desktop_* and card_* tools with the caller's own credential; present only where CRM_API_URL is set
  gateway -req-> crm-api  # the edge's /crm/* forward (routes.v1 `forward`): the record page's read, history and review, the desktop's desk/read, desk/arrange, desk/proposal and desk/undo (served while `desktop` is on), and the cards' card/list, card/read, card/create, card/update, card/members and card/membership (served while `desktop_cards` is on), with the caller's own key, present only where CRM_API_URL is set — and, on the service door, the flows tier's POST /internal/references and /internal/cards/offer over the internal tier
  gateway -req-> flows-api  # the service door's inbound leg (/to-flows): the internal-tier callers of flows-api (the signals service's POST /events/signal, a web client's POST /mail/sign-in) present X-Internal-Secret to the door, which forwards the allow-listed calls (FLOWS_INBOUND) with X-Vexa-Service-Key, so flows never receives the internal secret
  signals-service -read-> redis
  signals-service -req-> flows-api  # POST /events/signal through the gateway's service door (/to-flows: the door checks X-Internal-Secret and forwards with the flows key, so flows never receives the secret; X-Vexa-Service: signals): one event.v1 meeting.signal per wake, data = the buffer; the company's _global flow decides what a wake does. A publish edge: no flows, no wakes
  crm-api -req-> flows-api  # the crm outbox (python -m crm.outbox --watch, the crm-outbox process of the crm image): POST /events with the CRM's publish key (X-Flows-Publisher-Key, VEXA_FLOWS_CRM_PUBLISH_KEY: the CRM's own facts, no other flows route), one crm.record.changed per revision with its event.v2 envelope signed with the CRM's own Ed25519 key (VEXA_FACT_SEAL_KEY_FILE; flows verifies under its public half); marked delivered only on a 202. A publish edge: no flows, rows stay pending
  signals-service -req-> credentials-broker
  signals-service -call-> signal-model  # one call per confirmed line: the line, up to 24 lines before it and the brief's questions; answers a 0..1 score per label, parsed strictly
  meeting-api -call-> customer-webhook  # signed webhook.v1 delivery of meeting lifecycle, recording and transcription-ready events to the customer's registered URL
  brain-api -req-> brain-broker  # brain-api asks the broker to use a held credential for a declared outside call, each call signed with a role assertion (broker.v1, credential-broker.v1)
  brain-pkg -req-> brain-api  # an install is one batch of writes through the API, as the installing identity
  dashboard -req-> admin-api  # the dashboard's server, with the admin key: finds or makes the account of a person signing in, mints their API key, and the admin pages
  bot deployed-in runtime
  gateway, meeting-api, admin-api, runtime, redis, postgres, object-store, transcription deployed-in deploy
  flows-api, flows-worker deployed-in deploy

flows:
  live-transcript-flow: bot-writes-segments-stream -> collector-reads-segments -> collector-writes-tc
