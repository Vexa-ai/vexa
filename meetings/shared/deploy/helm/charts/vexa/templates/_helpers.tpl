{{/*
Common template helpers
*/}}

{{ define "vexa.name" -}}
{{ default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{ end -}}

{{ define "vexa.fullname" -}}
{{ if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := include "vexa.name" . -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "vexa.labels" -}}
app.kubernetes.io/name: {{ include "vexa.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name (.Chart.Version | replace "+" "_") | trunc 63 | regexFind "^.*[A-Za-z0-9]" }}
{{- end -}}

{{- define "vexa.selectorLabels" -}}
app.kubernetes.io/name: {{ include "vexa.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "vexa.componentName" -}}
{{- $root := index . 0 -}}
{{- $component := index . 1 -}}
{{- printf "%s-%s" (include "vexa.fullname" $root) $component | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- /* The chart's redis requires a password on its default user; a consumer of this URL carries the
REDIS_PASSWORD env entry (vexa.redisPasswordEnv) BEFORE it, which Kubernetes expands into $(REDIS_PASSWORD). */ -}}
{{- define "vexa.redisUrl" -}}
{{- if .Values.redis.enabled -}}
{{- printf "redis://:$(REDIS_PASSWORD)@%s.%s.svc.%s:%d/0" (include "vexa.componentName" (list . "redis")) .Release.Namespace .Values.global.clusterDomain (.Values.redis.service.port | int) -}}
{{- else -}}
{{- required "redisConfig.url is required when redis.enabled=false" .Values.redisConfig.url -}}
{{- end -}}
{{- end -}}

{{- define "vexa.redisPasswordEnv" -}}
{{- if .Values.redis.enabled }}
- name: REDIS_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ include "vexa.adminTokenSecretName" . }}
      key: REDIS_PASSWORD
{{- end }}
{{- end -}}

{{/*
The workspace store's path inside agent-api and inside every worker — agent-api's VEXA_WORKSPACES_DIR,
its store mountPath, and the runtime's VEXA_WORKSPACE_MOUNT_TARGET. They must be equal, or every
dispatch is refused, so all three are rendered from here.
*/}}
{{- define "vexa.workspacesDir" -}}
/workspaces
{{- end -}}

{{- define "vexa.redisHost" -}}
{{- if .Values.redis.enabled -}}
{{- printf "%s.%s.svc.%s" (include "vexa.componentName" (list . "redis")) .Release.Namespace .Values.global.clusterDomain -}}
{{- else -}}
{{- required "redisConfig.host is required when redis.enabled=false" .Values.redisConfig.host -}}
{{- end -}}
{{- end -}}

{{- define "vexa.redisPort" -}}
{{- if .Values.redis.enabled -}}
{{- .Values.redis.service.port | int -}}
{{- else -}}
{{- required "redisConfig.port is required when redis.enabled=false" .Values.redisConfig.port -}}
{{- end -}}
{{- end -}}

{{- define "vexa.dbHost" -}}
{{- if .Values.postgres.enabled -}}
{{- include "vexa.componentName" (list . "postgres") -}}
{{- else -}}
{{- required "database.host is required when postgres.enabled=false" .Values.database.host -}}
{{- end -}}
{{- end -}}

{{- /*
  vexa.dbHostEffective — the host every service SHOULD point at for DB.
  When pgbouncer.enabled=true, routes through the pgbouncer Service.
  Otherwise falls through to vexa.dbHost (direct Postgres). PgBouncer's
  own Deployment bypasses this helper and uses vexa.dbHost directly to
  avoid pointing at itself.
*/ -}}
{{- define "vexa.dbHostEffective" -}}
{{- if .Values.pgbouncer.enabled -}}
{{- include "vexa.componentName" (list . "pgbouncer") -}}
{{- else -}}
{{- include "vexa.dbHost" . -}}
{{- end -}}
{{- end -}}

{{- define "vexa.dbPortEffective" -}}
{{- if .Values.pgbouncer.enabled -}}
{{- .Values.pgbouncer.service.port | default 5432 -}}
{{- else -}}
{{- .Values.database.port -}}
{{- end -}}
{{- end -}}

{{/*
Where flows' operator key (VEXA_FLOWS_API_KEY) comes from when it is a Secret you manage rather than
a chart value: `flows.existingSecret`, else `secrets.existingSecretName` when `flows.apiKey` is empty.
Empty ⇒ the chart renders `flows.apiKey` into its own flows Secret, as it always has. A template-only
render (GitOps) names a Secret here so the key never sits in values.
*/}}
{{- define "vexa.flowsApiKeyExistingSecret" -}}
{{- if and .Values.flows.existingSecret .Values.flows.apiKey -}}
{{- fail "flows.apiKey and flows.existingSecret are both set — keep one: the key in values, or the Secret that carries VEXA_FLOWS_API_KEY" -}}
{{- end -}}
{{- if .Values.flows.existingSecret -}}
{{- .Values.flows.existingSecret -}}
{{- else if and (not .Values.flows.apiKey) .Values.secrets.existingSecretName -}}
{{- .Values.secrets.existingSecretName -}}
{{- end -}}
{{- end -}}

{{/* The Secret every consumer of VEXA_FLOWS_API_KEY reads it from. */}}
{{- define "vexa.flowsApiKeySecretName" -}}
{{- include "vexa.flowsApiKeyExistingSecret" . | default (include "vexa.componentName" (list . "flows")) -}}
{{- end -}}

{{/* flows' own containers take the flows Secret by envFrom; when the key lives in a Secret you
manage, they read it from there by name instead (an explicit env entry wins over envFrom). */}}
{{- define "vexa.flowsApiKeyEnv" -}}
{{- with include "vexa.flowsApiKeyExistingSecret" . -}}
- name: VEXA_FLOWS_API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ . | quote }}
      key: VEXA_FLOWS_API_KEY
{{- end -}}
{{- end -}}

{{/*
THE BOT MAILBOX (flows.mail) — invite-by-email against any IMAP server, Gmail being only the preset.
Nil-safe throughout: `helm upgrade --reuse-values` renders with the PREVIOUS chart's values, which
have no imap/smtp/ca blocks at all.

vexa.flowsMailboxEnabled — "true" when the flows-mailbox Deployment renders. An explicit bool in
flows.mail.enabled wins; unset, it is on exactly when an address is set (what an install that set
one already ran).
*/}}
{{- define "vexa.flowsMailboxEnabled" -}}
{{- $m := .Values.flows.mail | default dict -}}
{{- if kindIs "bool" $m.enabled -}}
{{- if $m.enabled -}}true{{- end -}}
{{- else if $m.address -}}true{{- end -}}
{{- end -}}

{{/* The Secret carrying the mailbox passwords, when the operator manages it; refuses both. */}}
{{- define "vexa.flowsMailExistingSecret" -}}
{{- $m := .Values.flows.mail | default dict -}}
{{- if and $m.existingSecret $m.appPassword -}}
{{- fail "flows.mail.appPassword and flows.mail.existingSecret are both set — keep one: the password in values, or the Secret that carries VEXA_MAIL_APP_PASSWORD" -}}
{{- end -}}
{{- $m.existingSecret | default "" -}}
{{- end -}}

{{/* Where the CA bundle is mounted in every flows container, when one is named. */}}
{{- define "vexa.flowsMailCaPath" -}}/etc/vexa/mail-ca/ca.pem{{- end -}}

{{- define "vexa.flowsMailCa" -}}
{{- $ca := (.Values.flows.mail | default dict).ca | default dict -}}
{{- if and $ca.configMapName $ca.secretName -}}
{{- fail "flows.mail.ca: set configMapName or secretName, not both" -}}
{{- end -}}
configMap: {{ $ca.configMapName | default "" | quote }}
secret: {{ $ca.secretName | default "" | quote }}
key: {{ $ca.key | default "ca.crt" | quote }}
{{- end -}}

{{/*
vexa.flowsMailEnv — the mail settings every flows container reads (the worker SENDS, the mailbox
READS, flows-api reports the capability). Rendered as explicit env entries, which win over the
flows Secret's envFrom. SMTP falls back to dashboard.mail when flows.mail.smtp.host is empty: the
deployment has ONE relay and an operator configures it once.
*/}}
{{- define "vexa.flowsMailEnv" -}}
{{- $m := .Values.flows.mail | default dict -}}
{{- $imap := $m.imap | default dict -}}
{{- $own := $m.smtp | default dict -}}
{{- $term := (.Values.dashboard | default dict).mail | default dict -}}
{{- $smtp := $own -}}
{{- if not $own.host -}}
{{- $smtp = dict "host" $term.smtpHost "port" $term.smtpPort "user" $term.user "secure" $term.secure "tlsInsecure" $term.tlsInsecure "tls" $own.tls -}}
{{- end -}}
{{- $ca := include "vexa.flowsMailCa" . | fromYaml -}}
{{- $existing := include "vexa.flowsMailExistingSecret" . -}}
- name: VEXA_MAIL_IMAP_HOST
  value: {{ $imap.host | default "" | toString | quote }}
- name: VEXA_MAIL_IMAP_PORT
  value: {{ $imap.port | default "" | toString | quote }}
- name: VEXA_MAIL_IMAP_TLS
  value: {{ $imap.tls | default "" | toString | quote }}
- name: VEXA_MAIL_IMAP_USER
  value: {{ $imap.user | default "" | toString | quote }}
- name: VEXA_MAIL_IMAP_FOLDER
  value: {{ $imap.folder | default "" | toString | quote }}
- name: VEXA_FLOWS_MAIL_AUTHSERV_ID
  value: {{ $m.authservId | default "" | toString | quote }}
- name: VEXA_FLOWS_MAIL_AUTH_MODE
  value: {{ $m.authMode | default "mta" | toString | quote }}
- name: VEXA_MAIL_SMTP_HOST
  value: {{ $smtp.host | default "" | toString | quote }}
- name: VEXA_MAIL_SMTP_PORT
  value: {{ $smtp.port | default "" | toString | quote }}
- name: VEXA_MAIL_SMTP_TLS
  value: {{ $smtp.tls | default "" | toString | quote }}
- name: VEXA_MAIL_SMTP_USER
  value: {{ $smtp.user | default "" | toString | quote }}
- name: VEXA_MAIL_SMTP_SECURE
  value: {{ $smtp.secure | default "" | toString | quote }}
- name: VEXA_MAIL_SMTP_TLS_INSECURE
  value: {{ $smtp.tlsInsecure | default "" | toString | quote }}
- name: VEXA_MAIL_SMTP_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ $existing | default (include "vexa.adminTokenSecretName" .) | quote }}
      key: VEXA_MAIL_SMTP_PASSWORD
      optional: true
{{- /* THE RELAY PASSWORD BY REFERENCE: broker:mail/<name>, read by flows from the
credential broker with the broker's sensors key, mounted below. Set, it is the only source. */}}
{{- if $own.passwordRef }}
{{- if not (include "vexa.credentialBrokerEnabled" .) }}
{{- fail "flows.mail.smtp.passwordRef needs the credential broker (agentApi.enabled and credentialBroker.enabled)" -}}
{{- end }}
{{- if not (regexMatch "^broker:mail/[a-z0-9][a-z0-9_.-]{0,62}$" $own.passwordRef) }}
{{- fail "flows.mail.smtp.passwordRef must be broker:mail/<name> (lowercase name)" -}}
{{- end }}
- name: VEXA_MAIL_SMTP_PASSWORD_REF
  value: {{ $own.passwordRef | quote }}
- name: VEXA_FLOWS_SENSORS_BROKER_URL
  value: {{ include "vexa.credentialBrokerUrl" . | quote }}
- name: VEXA_FLOWS_SENSORS_KEY_FILE
  value: /run/vexa-connections/sensors/key
{{- end }}
{{- /* The recipient allowlist: set, mail to anybody else is diverted, never sent. */}}
- name: VEXA_MAIL_RECIPIENT_ALLOW
  value: {{ $m.recipientAllow | default "" | toString | quote }}
{{- if $existing }}
- name: VEXA_MAIL_APP_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ $existing | quote }}
      key: VEXA_MAIL_APP_PASSWORD
{{- end }}
{{- if or $ca.configMap $ca.secret }}
- name: VEXA_MAIL_IMAP_CA_FILE
  value: {{ include "vexa.flowsMailCaPath" . | quote }}
- name: VEXA_MAIL_SMTP_CA_FILE
  value: {{ include "vexa.flowsMailCaPath" . | quote }}
{{- end }}
{{- end -}}

{{/* The CA bundle's volume and mount (nothing when no bundle is named). */}}
{{- define "vexa.flowsMailCaVolume" -}}
{{- $ca := include "vexa.flowsMailCa" . | fromYaml -}}
{{- if ((.Values.flows.mail | default dict).smtp | default dict).passwordRef }}
- name: flows-broker-key
  secret:
    secretName: {{ include "vexa.credentialBrokerKeys" . | quote }}
    defaultMode: 0440
    items: [{key: sensors.key, path: sensors/key}]
{{- end }}
{{- if $ca.configMap }}
- name: mail-ca
  configMap:
    name: {{ $ca.configMap | quote }}
    items: [{key: {{ $ca.key | quote }}, path: ca.pem}]
{{- else if $ca.secret }}
- name: mail-ca
  secret:
    secretName: {{ $ca.secret | quote }}
    items: [{key: {{ $ca.key | quote }}, path: ca.pem}]
{{- end }}
{{- end -}}

{{- define "vexa.flowsMailCaMount" -}}
{{- $ca := include "vexa.flowsMailCa" . | fromYaml -}}
{{- if ((.Values.flows.mail | default dict).smtp | default dict).passwordRef }}
- name: flows-broker-key
  mountPath: /run/vexa-connections
  readOnly: true
{{- end }}
{{- if or $ca.configMap $ca.secret }}
- name: mail-ca
  mountPath: /etc/vexa/mail-ca
  readOnly: true
{{- end }}
{{- end -}}

{{- define "vexa.adminTokenSecretName" -}}
{{- if .Values.secrets.existingSecretName -}}
{{- .Values.secrets.existingSecretName -}}
{{- else -}}
{{- include "vexa.componentName" (list . "secrets") -}}
{{- end -}}
{{- end -}}

{{/* The on-demand bot image the runtime spawns (BROWSER_IMAGE). The bot is published, never built by
this chart. runtime.browserImage is the explicit value; global.imageTag (set) pins the standard repo. */}}
{{/*
The instance's administrators for admin-api's VEXA_ADMIN_EMAILS: `adminApi.adminEmails`.
*/}}
{{- define "vexa.adminEmails" -}}
{{- .Values.adminApi.adminEmails | default "" -}}
{{- end -}}

{{/* The default tag of every image this chart deploys: the release the chart belongs to,
`v<appVersion>` — an immutable tag, never a moving pointer such as `latest`. A component's own
`image.tag` or `global.imageTag` overrides it. */}}
{{- define "vexa.releaseTag" -}}
{{- printf "v%s" .Chart.AppVersion -}}
{{- end -}}

{{/*
A component's image: repository@digest when image.digest is set, else repository:tag, where the tag is
global.imageTag, then image.tag, then the chart's release. A digest beside any tag is refused at
render: one of the two would be ignored without a word.

Call: include "vexa.imageRef" (dict "root" . "image" .Values.gateway.image "useGlobalTag" true)
*/}}
{{- define "vexa.imageRef" -}}
{{- $root := required "vexa.imageRef requires root" .root -}}
{{- $image := required "vexa.imageRef requires image" .image -}}
{{- $repository := required "image.repository is required" $image.repository -}}
{{- $digest := default "" $image.digest -}}
{{- $tag := default "" $image.tag -}}
{{- $globalTag := "" -}}
{{- if .useGlobalTag -}}
{{- $globalTag = default "" $root.Values.global.imageTag -}}
{{- end -}}
{{- if $digest -}}
{{- if not (regexMatch "^sha256:[0-9a-f]{64}$" $digest) -}}
{{- fail (printf "invalid image digest %q for %s: expected sha256 followed by 64 lowercase hexadecimal characters" $digest $repository) -}}
{{- end -}}
{{- if or $tag $globalTag -}}
{{- fail (printf "image %s selects digest %s but also selects a mutable tag; clear image.tag and global.imageTag" $repository $digest) -}}
{{- end -}}
{{- printf "%s@%s" $repository $digest -}}
{{- else -}}
{{- $effectiveTag := default $tag $globalTag -}}
{{- if .useGlobalTag -}}
{{- $effectiveTag = default (include "vexa.releaseTag" $root) $effectiveTag -}}
{{- end -}}
{{- required (printf "image.tag is required for %s when image.digest is empty" $repository) $effectiveTag | printf "%s:%s" $repository -}}
{{- end -}}
{{- end -}}

{{- define "vexa.botImage" -}}
{{- if .Values.runtime.browserImage -}}
{{- .Values.runtime.browserImage -}}
{{- else if .Values.global.imageTag -}}
{{- printf "vexaai/vexa-bot:%s" .Values.global.imageTag -}}
{{- else -}}
{{- printf "vexaai/vexa-bot:%s" (include "vexa.releaseTag" .) -}}
{{- end -}}
{{- end -}}

{{/* The agent-api image ref (AGENT_IMAGE the runtime spawns workers from). global.imageTag wins. */}}
{{- define "vexa.agentImage" -}}
{{- if and .Values.runtime.agentImage (not .Values.global.imageTag) -}}
{{- .Values.runtime.agentImage -}}
{{- else -}}
{{- include "vexa.imageRef" (dict "root" . "image" .Values.agentApi.image "useGlobalTag" true) -}}
{{- end -}}
{{- end -}}

{{/* The agent-worker image ref (AGENT_WORKER_IMAGE; the dedicated worker build — core/agent/worker/Dockerfile — NOT the agent-api image).
global.imageTag replaces the TAG only: the repository is runtime.agentWorkerImage's, so an install that
mirrors the images (Harbor, a GitLab registry) and pins one tag gets its workers from the mirror, like
every other image. It used to be a literal Docker Hub `agent-worker:<tag>` reference, so a mirrored install
spawned every chat worker from Docker Hub and, offline, none started. */}}
{{- define "vexa.agentWorkerImage" -}}
{{- $img := .Values.runtime.agentWorkerImage | default (printf "vexaai/vexa-agent-worker:%s" (include "vexa.releaseTag" .)) -}}
{{- if .Values.global.imageTag -}}
{{- printf "%s:%s" (regexReplaceAll "(@sha256:[a-f0-9]+|:[^:/]+)$" $img "") .Values.global.imageTag -}}
{{- else -}}
{{- $img -}}
{{- end -}}
{{- end -}}

{{/*
THE FLOWS DATABASE (requirements row D3). Flows keeps its tables in the main database
(database.name) unless flows.databaseName names another one, which the operator creates: Vexa never
creates a database, so no role needs CREATEDB.
*/}}
{{- define "vexa.flowsDatabaseName" -}}
{{- .Values.flows.databaseName | default .Values.database.name -}}
{{- end -}}

{{/*
The ensure-db init container on every flows Deployment, or nothing. It creates nothing; it stops the
Pod with the step to take when
  - flows.databaseName names a database that does not exist (ask the DBA to create it, or unset
    flows.databaseName), or
  - flows.databaseName is unset, the main database has no flows tables, and a database named "flows"
    (where flows kept its tables while that was the default) has some or cannot be read: set
    flows.databaseName: flows to keep using it.
Rendered when flows.databaseName is unset or names another database; flows.databaseName set to
database.name skips it.
*/}}
{{- define "vexa.flowsDbCheck" -}}
{{- $name := include "vexa.flowsDatabaseName" . -}}
{{- if or (not .Values.flows.databaseName) (ne $name .Values.database.name) -}}
- name: ensure-db
  {{- include "vexa.containerSecurityContext" . | nindent 2 }}
  image: {{ include "vexa.flowsImage" . | quote }}
  command: ["python", "-c"]
  args:
    - |
      import os, sys
      from sqlalchemy import text
      from flows import pg_engine
      e = os.environ
      name, shared, legacy = e["FLOWS_DB_NAME"], e["FLOWS_DB_SHARED"] == "1", "flows"
      def url(db):
          return ("postgresql+pg8000://" + e["DB_USER"] + ":" + e["DB_PASSWORD"] + "@" + e["DB_HOST"]
                  + ":" + e["DB_PORT"] + "/" + db + "?sslmode=" + e["DB_SSL_MODE"])
      def stop(msg):
          print("STOP: " + msg, file=sys.stderr)
          sys.exit(1)
      def has_flows_tables(db):
          with pg_engine(url(db)).connect() as c:
              return c.execute(text("SELECT to_regclass('public.flow_version')")).scalar() is not None
      with pg_engine(url(e["DB_NAME"])).connect() as c:
          def present(n):
              return c.execute(text("SELECT 1 FROM pg_database WHERE datname=:n"), {"n": n}).first() is not None
          if not shared:
              if not present(name):
                  stop("flows.databaseName is " + repr(name) + " and no database of that name exists. "
                       "Vexa does not create databases: ask your DBA to create it, owned by "
                       + repr(e["DB_USER"]) + ", or unset flows.databaseName so flows keeps its "
                       "tables in the main database " + repr(e["DB_NAME"]) + ".")
              print("flows uses database " + name)
              sys.exit(0)
          legacy_there = name != legacy and present(legacy)
      if not legacy_there or has_flows_tables(name):
          print("flows uses database " + name)
          sys.exit(0)
      try:
          old = has_flows_tables(legacy)
      except Exception as exc:
          stop("a database named 'flows' exists and this role cannot read it (" + exc.__class__.__name__
               + "). If it holds flows data from an earlier release, set flows.databaseName: flows "
               "to keep using it; if it belongs to something else, set flows.databaseName: "
               + repr(name) + " to keep flows in the main database.")
      if old:
          stop("flows data from an earlier release is in the database 'flows', which was the default "
               "then. Set flows.databaseName: flows to keep using it. To move flows into the main "
               "database instead, copy its tables into " + repr(name) + " first, then set "
               "flows.databaseName: " + repr(name) + ".")
      print("flows uses database " + name + " (the database 'flows' holds no flows tables)")
  env:
    - name: DB_USER
      valueFrom:
        secretKeyRef:
          name: {{ include "vexa.postgresCredentialsSecretName" . | quote }}
          key: POSTGRES_USER
    - name: DB_PASSWORD
      valueFrom:
        secretKeyRef:
          name: {{ include "vexa.postgresCredentialsSecretName" . | quote }}
          key: POSTGRES_PASSWORD
    - name: DB_NAME
      valueFrom:
        secretKeyRef:
          name: {{ include "vexa.postgresCredentialsSecretName" . | quote }}
          key: POSTGRES_DB
    - name: DB_HOST
      value: {{ include "vexa.dbHostEffective" . | quote }}
    - name: DB_PORT
      value: {{ include "vexa.dbPortEffective" . | quote }}
    - name: DB_SSL_MODE
      value: {{ .Values.database.sslMode | quote }}
    - name: FLOWS_DB_NAME
      value: {{ $name | quote }}
    - name: FLOWS_DB_SHARED
      value: {{ ternary "1" "0" (eq $name .Values.database.name) | quote }}
  {{- /* every container declares cpu+memory requests and limits (S6): with none, a namespace
  LimitRange's default can OOMKill a check that imports SQLAlchemy before it reaches the database */}}
  resources:
    requests: {cpu: 50m, memory: 96Mi}
    limits: {cpu: 250m, memory: 256Mi}
{{- end -}}
{{- end -}}

{{/* The flows-tier image ref (flows-api + flows-worker + flows-mailbox + the ensure-db
initContainer — one image, four entrypoints). Same shape as vexa.botImage: an explicit
flows.image wins, otherwise global.imageTag pins the standard repo, otherwise the chart's own
default tag. It used to be a bare `vexaai/vexa-flows:dev` value — a MUTABLE tag, and one the
release's build-once promotion could never pin, so the flows tier alone floated while every other
service moved to the release digest (A12). */}}
{{- define "vexa.flowsImage" -}}
{{- /* BOTH SHAPES, on purpose (0.12.27). `flows.image` is the STRUCTURED {repository, tag} every
other v0.12 component uses — it had to become one for #1537, because the publisher's pin injector
merges {flows: {image: {tag: <version>@sha256:...}}} over these values and merging a map over a
string drops the repository silently. It is ALSO still accepted as a FLAT REF string, which is how
a publisher digest-pins the whole tier in one value; that override wins over everything. Otherwise
the tag follows `global.imageTag` exactly like admin-api, gateway, meeting-api, runtime and
dashboard do, so the flows tier can no longer float on a mutable `:dev` while the rest of a release
moves to its digest (A12). One resolver, six call sites. */}}
{{- $img := .Values.flows.image -}}
{{- if and (kindIs "string" $img) (ne ($img | toString) "") -}}
{{- $img -}}
{{- else if and (kindIs "map" $img) (get $img "digest") -}}
{{- if .Values.flows.imageTag -}}{{- fail "flows.image.digest is set beside flows.imageTag; clear the tag" -}}{{- end -}}
{{- $repo := get $img "repository" | default .Values.flows.imageRepository | default "vexaai/vexa-flows" -}}
{{- include "vexa.imageRef" (dict "root" . "image" (dict "repository" $repo "tag" (get $img "tag") "digest" (get $img "digest")) "useGlobalTag" true) -}}
{{- else -}}
{{- $repo := "vexaai/vexa-flows" -}}
{{- $tag := include "vexa.releaseTag" . -}}
{{- if .Values.flows.imageRepository -}}{{- $repo = .Values.flows.imageRepository -}}{{- end -}}
{{- if .Values.flows.imageTag -}}{{- $tag = .Values.flows.imageTag -}}{{- end -}}
{{- if kindIs "map" $img -}}
{{- if (get $img "repository") -}}{{- $repo = (get $img "repository") -}}{{- end -}}
{{- if (get $img "tag") -}}{{- $tag = (get $img "tag") -}}{{- end -}}
{{- end -}}
{{- if .Values.global.imageTag -}}{{- $tag = .Values.global.imageTag -}}{{- end -}}
{{- printf "%s:%s" $repo $tag -}}
{{- end -}}
{{- end -}}

{{/*
The database passwords published in this repository — the bundled database refuses them as an
explicit value, and the postgres-password hook moves an install off them. The same list compose's
postgres and Lite's entrypoint refuse.
*/}}
{{- define "vexa.publishedDbPasswords" -}}
["postgres","password","vexa-internal-secret","lite-internal-secret","changeme","change-me","CHANGE-ME","default","secret"]
{{- end -}}

{{- define "vexa.postgresCredentialsSecretName" -}}
{{- if .Values.database.existingSecret -}}
{{- .Values.database.existingSecret -}}
{{- else if .Values.postgres.enabled -}}
{{- .Values.postgres.credentialsSecretName | default "postgres-credentials" -}}
{{- else -}}
{{- required "postgres.credentialsSecretName must name a pre-existing Secret when postgres.enabled=false (keys: POSTGRES_PASSWORD, POSTGRES_USER, POSTGRES_DB)" .Values.postgres.credentialsSecretName -}}
{{- end -}}
{{- end -}}

{{/*
vexa.topologySpreadConstraints — render pod topology spread constraints for a component.

Call:  include "vexa.topologySpreadConstraints" (list $root $componentValues "component-name")
  - $root           = the template root context (.)
  - $componentValues = that component's values map (e.g. .Values.gateway)
  - "component-name" = the value of its app.kubernetes.io/component label (e.g. "gateway")

Per-component `.topologySpreadConstraints` wins over `global.topologySpreadConstraints`
(same override shape as replicaCount/resources). Each constraint that omits `labelSelector`
gets the component's OWN pod selector injected — name + instance + component — so the default
meaning is "spread THIS component's replicas across the topology", which is the part users get
wrong when they hand-write it. A constraint that carries its own labelSelector is rendered
verbatim. Renders NOTHING when neither global nor per-component constraints are set (empty
default is byte-identical to a chart without the field).
*/}}
{{- define "vexa.topologySpreadConstraints" -}}
{{- $root := index . 0 -}}
{{- $componentValues := index . 1 -}}
{{- $component := index . 2 -}}
{{- $constraints := $componentValues.topologySpreadConstraints | default $root.Values.global.topologySpreadConstraints -}}
{{- if $constraints -}}
{{- $selector := dict "matchLabels" (dict "app.kubernetes.io/name" (include "vexa.name" $root) "app.kubernetes.io/instance" $root.Release.Name "app.kubernetes.io/component" $component) -}}
topologySpreadConstraints:
{{- range $constraints }}
{{- if hasKey . "labelSelector" }}
  -{{ toYaml . | nindent 4 }}
{{- else }}
  -{{ toYaml (merge (deepCopy .) (dict "labelSelector" $selector)) | nindent 4 }}
{{- end }}
{{- end }}
{{- end -}}
{{- end -}}

{{/*
vexa.systemTolerations — the tolerations of every SYSTEM pod the chart renders.

  = global.tolerations
  + node.kubernetes.io/not-ready and node.kubernetes.io/unreachable (NoExecute) with
    tolerationSeconds = global.systemPods.nodeLossTolerationSeconds, when that is set.

Without it Kubernetes injects 300 s for both keys, so a single-replica component on a node that
died stays bound to it for the node-monitor grace plus 300 s before it is rescheduled. A node-loss
entry already in global.tolerations is replaced, never duplicated. Renders a YAML list, or nothing
when the result is empty (so `with` drops the field exactly as before).

Call:  {{- with include "vexa.systemTolerations" $ }}
       tolerations:
         {{- . | nindent 8 }}
       {{- end }}

NEVER for spawned bot / agent-worker Pods: the runtime stamps those from
runtime.workloadScheduling.<class>.tolerations, RUNTIME_K8S_TOLERATIONS (runtime.tolerations |
default global.tolerations) and daemonset-bot-seccomp's own chain, none of which read this helper.
gate:helm asserts both halves.
*/}}
{{- define "vexa.systemTolerations" -}}
{{- $nodeLoss := list "node.kubernetes.io/not-ready" "node.kubernetes.io/unreachable" -}}
{{- $seconds := (.Values.global.systemPods).nodeLossTolerationSeconds -}}
{{- $out := list -}}
{{- range .Values.global.tolerations -}}
{{- if not (and $seconds (has .key $nodeLoss)) -}}
{{- $out = append $out . -}}
{{- end -}}
{{- end -}}
{{- if $seconds -}}
{{- range $nodeLoss -}}
{{- $out = append $out (dict "key" . "operator" "Exists" "effect" "NoExecute" "tolerationSeconds" (int $seconds)) -}}
{{- end -}}
{{- end -}}
{{- if $out -}}
{{- toYaml $out -}}
{{- end -}}
{{- end -}}


{{- define "vexa.deploymentStrategy" -}}
{{/*
v0.10.5.3 Pack H — zero-downtime rolling update.

Pre-fix: maxSurge: 0, maxUnavailable: 1. With replicaCount: 1, this killed
the OLD pod before creating the NEW pod, causing 502s during any image
bump (e.g. the v0.10.5.2 cycle outage where dashboard + webapp went 502
because new image tags didn't exist on the registry — old pods were
already killed by the time helm upgrade tried to create the new pods).

Post-fix: maxSurge: 1, maxUnavailable: 0. NEW pod is created first;
helm waits until it's Ready before killing the OLD. With --atomic --wait
on the helm upgrade call (release-helm-upgrade-safe Make target),
failed image pulls auto-rollback without ever exposing the outage.

Works on replicaCount=1 (1 old -> 1 old + 1 new -> 1 new) and
replicaCount>1 (rolling progresses one extra at a time).
*/}}
strategy:
  type: RollingUpdate
  rollingUpdate:
    maxSurge: 1
    maxUnavailable: 0
{{- end -}}

{{/*
v0.10.5 Pack C.5 — Redis durability paired invariant.

AOF (appendonly + appendfsync) is the per-write durability mechanism.
`stop-writes-on-bgsave-error: no` allows writes to continue when the
snapshot mechanism fails (block-volume hiccup, disk-full, fsync stall) —
which is non-blocking when AOF is on. Setting `stop-writes-on-bgsave-error: yes`
WITHOUT `appendonly: yes` would create a write-loss window: Redis would
accept writes that aren't durable anywhere if BGSAVE fails. Refuse to render.

The 2026-04-21 redis-storage-cascade incident was triggered by exactly
this anti-pattern: BGSAVE failed, default `stop-writes-on-bgsave-error: yes`
froze writes for 46 min. With AOF + bgsave-error: no, BGSAVE failures
become non-blocking. Industry-standard Redis-as-stream-buffer config.
*/}}
{{- define "vexa.validateRedisDurability" -}}
{{- $aof := .Values.redis.durability.appendonly | default "yes" -}}
{{- $bgsaveBlocks := .Values.redis.durability.stopWritesOnBgsaveError | default "no" -}}
{{- if and (eq $bgsaveBlocks "yes") (ne $aof "yes") -}}
{{- required "INVALID redis.durability config: stopWritesOnBgsaveError=yes requires appendonly=yes (paired AOF + BGSAVE durability invariant — see v0.10.5 Pack C.5). Without AOF, blocking writes on BGSAVE failure means writes that arrive while BGSAVE is failing have no durable record anywhere." "" -}}
{{- end -}}
{{- end -}}

{{/*
Object storage — storage.s3, the operator's own S3-compatible bucket (the only place recordings go).

vexa.s3 resolves storage.s3 with its defaults applied IN THE TEMPLATE, as YAML for `fromYaml`:
  {{- $s3 := include "vexa.s3" . | fromYaml }}
In-template defaults, nil-safe on a missing `storage` key, because `helm upgrade --reuse-values`
renders with the PREVIOUS chart's default values: from a MinIO-era release there is no `storage`
block at all, and a nil dereference would bury the guard's message under a template error.
*/}}
{{- define "vexa.s3" -}}
{{- $s3 := (.Values.storage | default dict).s3 | default dict -}}
{{- $ca := $s3.caBundle | default dict -}}
endpoint: {{ $s3.endpoint | default "" | toString | trim | quote }}
bucket: {{ $s3.bucket | default "" | toString | trim | quote }}
region: {{ $s3.region | default "us-east-1" | toString | trim | quote }}
pathStyle: {{ ne (toString $s3.forcePathStyle) "false" }}
existingSecret: {{ $s3.existingSecret | default "" | toString | trim | quote }}
accessKeyIdKey: {{ $s3.accessKeyIdKey | default "AWS_ACCESS_KEY_ID" | quote }}
secretAccessKeyKey: {{ $s3.secretAccessKeyKey | default "AWS_SECRET_ACCESS_KEY" | quote }}
caConfigMap: {{ $ca.configMapName | default "" | quote }}
caSecret: {{ $ca.secretName | default "" | quote }}
caKey: {{ $ca.key | default "ca.crt" | quote }}
{{- end -}}

{{/* Where recordings go: storage.backend, s3 when unset (a values file from before the key existed). */}}
{{- define "vexa.storage.backend" -}}
{{- (.Values.storage | default dict).backend | default "s3" | toString | trim | lower -}}
{{- end -}}

{{/*
vexa.storage.validate — render-time guards, called from templates/validate-storage.yaml. Each one
stops install/upgrade/template with a message that names what to set; none of them falls back to
storage inside a pod.
  1. a stale `minio.enabled: true` — the built-in MinIO is gone from this chart;
  2. storage.s3 without endpoint, bucket or existingSecret (every missing key named at once), unless
     recordings go elsewhere (storage.backend) and nothing else uses it; and storage.azure without its
     container or its one way in, or storage.gcs without its bucket;
  3. an endpoint that is not a full http(s) URL, a region that could not be a region, or a CA
     bundle named twice;
  4. meetingApi.extraEnv setting a storage variable the chart now sets from storage.s3, or an AWS
     variable that overrides the mounted client config — Kubernetes accepts duplicate env names,
     and botocore prefers environment settings and shared-credentials profiles to the config.
*/}}
{{- define "vexa.storage.validate" -}}
{{- $minio := .Values.minio | default dict -}}
{{- if eq (toString $minio.enabled) "true" -}}
{{- fail (printf "minio.enabled=true is no longer supported: this chart no longer runs MinIO, whose images can no longer be pulled. Recordings are stored in your own S3-compatible bucket: set storage.s3.endpoint, storage.s3.bucket and storage.s3.existingSecret, and remove minio.enabled from your values (with --reuse-values, which keeps the previous chart's defaults, pass --set minio.enabled=false). If this release ran the built-in MinIO, copy its objects to your bucket before you upgrade; the upgrade does not delete the PVC data-%s-0. Steps: https://docs.vexa.ai/deployment-kubernetes#upgrading-from-the-built-in-minio" (include "vexa.componentName" (list . "minio"))) -}}
{{- end -}}
{{- if .Values.meetingApi.enabled -}}
{{- $s3 := include "vexa.s3" . | fromYaml -}}
{{- $backend := include "vexa.storage.backend" . -}}
{{- if not (has $backend (list "s3" "azure" "gcs")) -}}
{{- fail (printf "storage.backend must be s3, azure or gcs (got %q)" $backend) -}}
{{- end -}}
{{- if eq $backend "azure" -}}
{{- $az := .Values.storage.azure | default dict -}}
{{- if not $az.container -}}
{{- fail "storage.backend=azure needs storage.azure.container, an existing Azure Blob container" -}}
{{- end -}}
{{- if eq (empty $az.existingSecret) (empty $az.accountUrl) -}}
{{- fail "storage.backend=azure needs one of storage.azure.existingSecret (a Secret holding the account's connection string) and storage.azure.accountUrl (https://<account>.blob.core.windows.net, with a workload identity)" -}}
{{- end -}}
{{- end -}}
{{- if and (eq $backend "gcs") (not (.Values.storage.gcs | default dict).bucket) -}}
{{- fail "storage.backend=gcs needs storage.gcs.bucket, an existing Google Cloud Storage bucket" -}}
{{- end -}}
{{- $botAuth := has (lower (trim (toString .Values.meetingApi.botAuthenticated))) (list "true" "1" "yes" "on") -}}
{{- $s3Used := or (eq $backend "s3") $botAuth $s3.endpoint $s3.bucket $s3.existingSecret (((.Values.adminApi | default dict).photos | default dict).existingSecret) (((((.Values.agentApi | default dict).sessions) | default dict).s3 | default dict).existingSecret) -}}
{{- if $s3Used -}}
{{- $missing := list -}}
{{- range $k := list "endpoint" "bucket" "existingSecret" -}}
{{- if not (get $s3 $k) -}}
{{- $missing = append $missing (printf "storage.s3.%s" $k) -}}
{{- end -}}
{{- end -}}
{{- if and $missing $botAuth (ne $backend "s3") -}}
{{- fail (printf "meetingApi.botAuthenticated needs storage.s3 also with storage.backend=%s, missing: %s. storage.backend moves recordings only: the bots' saved browser sessions stay in the S3-compatible store, and meeting-api writes them with the keys in storage.s3.existingSecret. Set storage.s3, or turn meetingApi.botAuthenticated off." $backend (join ", " $missing)) -}}
{{- end -}}
{{- if $missing -}}
{{- fail (printf "storage.s3 is incomplete, missing: %s. Vexa stores recordings in your own S3-compatible bucket and this chart runs no object store. Set storage.s3.endpoint (a full URL, e.g. https://s3.eu-central-1.amazonaws.com), storage.s3.bucket (an existing bucket) and storage.s3.existingSecret (a Secret holding the keys %s and %s). Upgrading a release that ran the built-in MinIO? Copy its objects to your bucket first: https://docs.vexa.ai/deployment-kubernetes#upgrading-from-the-built-in-minio" (join ", " $missing) $s3.accessKeyIdKey $s3.secretAccessKeyKey) -}}
{{- end -}}
{{- if not (regexMatch "^https?://[^/?#\\s]+(/\\S*)?$" (lower $s3.endpoint)) -}}
{{- fail (printf "storage.s3.endpoint must be a full URL starting with https:// or http:// (got %q)" $s3.endpoint) -}}
{{- end -}}
{{- if not (regexMatch "^[A-Za-z0-9._-]+$" $s3.region) -}}
{{- fail (printf "storage.s3.region must be a region name such as us-east-1 (got %q)" $s3.region) -}}
{{- end -}}
{{- if and $s3.caConfigMap $s3.caSecret -}}
{{- fail "storage.s3.caBundle: set configMapName or secretName, not both" -}}
{{- end -}}
{{- end -}}
{{- $chartSet := list "S3_ENDPOINT" "S3_ACCESS_KEY" "S3_SECRET_KEY" "MINIO_ENDPOINT" "MINIO_SECURE" "MINIO_BUCKET" "MINIO_ACCESS_KEY" "MINIO_SECRET_KEY" "STORAGE_BACKEND" "AZURE_STORAGE_CONNECTION_STRING" "AZURE_STORAGE_ACCOUNT_URL" "AZURE_STORAGE_CONTAINER" "GCS_BUCKET" "AWS_CONFIG_FILE" "AWS_DEFAULT_REGION" "AWS_CA_BUNDLE" "AWS_PROFILE" "AWS_SHARED_CREDENTIALS_FILE" -}}
{{- $clash := list -}}
{{- range .Values.meetingApi.extraEnv -}}
{{- if has .name $chartSet -}}
{{- $clash = append $clash .name -}}
{{- end -}}
{{- end -}}
{{- if $clash -}}
{{- fail (printf "meetingApi.extraEnv sets %s, which the chart now sets from storage.s3. Put the value in storage.s3 and remove it from meetingApi.extraEnv. (STORAGE_BACKEND, AZURE_STORAGE_* and GCS_BUCKET: storage.backend, storage.azure and storage.gcs.)" (join ", " $clash)) -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
Pod-level and container-level securityContext, both gated by `global.securityContext.deliver`.

Emitted as the WHOLE key (`securityContext:` included) so that `deliver: false` renders no key at
all rather than an empty map — on OpenShift the absence is the point: `restricted-v2` injects the
context and rejects a spec that supplies a conflicting one. `deliver` is stripped from the rendered
container context (it is our switch, not a Kubernetes field).

A values file that replaces `global.securityContext` wholesale without naming `deliver` keeps the
old behaviour: missing key == true, so no existing install changes shape on upgrade.

Call with the root context and the indent of the key itself:
    {{- include "vexa.podSecurityContext" . | nindent 6 }}          # under spec.template.spec
    {{- include "vexa.containerSecurityContext" . | nindent 10 }}   # under a container
*/}}
{{- define "vexa.securityContextDeliver" -}}
{{- $sc := .Values.global.securityContext | default dict -}}
{{- if hasKey $sc "deliver" }}{{ $sc.deliver }}{{ else }}true{{ end }}
{{- end -}}

{{- define "vexa.podSecurityContext" -}}
{{- if eq (include "vexa.securityContextDeliver" .) "true" -}}
securityContext:
  {{- toYaml (.Values.global.podSecurityContext | default dict) | nindent 2 }}
{{- end -}}
{{- end -}}

{{/*
The pod securityContext for a workload whose image runs as the unprivileged uid 10001 (its
Dockerfile USER: gateway, admin-api, meeting-api, mcp, flows): the global pod context plus
runAsNonRoot, that uid and gid, and fsGroup 10001 so a Secret it mounts group-readable (the
gateway's signing key, 0440) is readable by it. The global values win where both are set (an
OpenShift range, say). Same `deliver` gate as vexa.podSecurityContext.
*/}}
{{- define "vexa.nonRootPodSecurityContext" -}}
{{- if eq (include "vexa.securityContextDeliver" .) "true" -}}
securityContext:
  {{- toYaml (merge (deepCopy (.Values.global.podSecurityContext | default dict)) (dict "runAsNonRoot" true "runAsUser" 10001 "runAsGroup" 10001 "fsGroup" 10001)) | nindent 2 }}
{{- end -}}
{{- end -}}

{{/*
The runtime's spawn backend, as the runtime itself reads RUNTIME_BACKEND (trimmed, lower-cased), so
the chart and the runtime can never disagree: `K8s` is k8s here too (its ServiceAccount, RBAC and
non-root Pod), not a root Pod with no ServiceAccount. Anything but k8s or docker fails the render.
*/}}
{{- define "vexa.runtimeBackend" -}}
{{- $b := (.Values.runtime.backend | default "" | toString | trim | lower) -}}
{{- if not (has $b (list "k8s" "docker")) -}}
{{- fail (printf "runtime.backend must be k8s or docker, got %q" (toString .Values.runtime.backend)) -}}
{{- end -}}
{{- $b -}}
{{- end -}}

{{/*
The pod securityContext for a Vexa image that runs as 10001 but whose workload here needs root: the
runtime on the docker backend, which opens the container engine's socket. The global pod context
(seccomp and the rest) plus uid and gid 0, and uid and gid 0 win over any global uid or gid: the
workload cannot run without them. A global runAsNonRoot: true contradicts it, so the render fails
and names the conflict instead of rendering a Pod the kubelet would refuse. Same `deliver` gate.
*/}}
{{- define "vexa.rootPodSecurityContext" -}}
{{- if eq (include "vexa.securityContextDeliver" .) "true" -}}
{{- $global := .Values.global.podSecurityContext | default dict -}}
{{- if $global.runAsNonRoot -}}
{{- fail "runtime.backend=docker runs the runtime as root (it opens the container engine's socket), and global.podSecurityContext.runAsNonRoot is true: use runtime.backend=k8s, or unset runAsNonRoot" -}}
{{- end -}}
{{- $ctx := deepCopy $global -}}
{{- $_ := set $ctx "runAsUser" 0 -}}
{{- $_ := set $ctx "runAsGroup" 0 -}}
securityContext:
  {{- toYaml $ctx | nindent 2 }}
{{- end -}}
{{- end -}}

{{/*
The pod securityContext for a third-party image the chart runs as it ships (postgres, redis,
pgbouncer): only the seccomp profile of global.podSecurityContext (RuntimeDefault by default), so a
uid or fsGroup an operator sets for Vexa's own images never reaches an upstream entrypoint. Same
`deliver` gate; renders nothing when the profile is unset.
*/}}
{{/*
THE DNS EGRESS RULE every policy that allows egress starts with: the cluster's DNS Pods
(networkPolicy.dns.to) on networkPolicy.dns.ports, UDP and TCP. Policies match after the Service's
address is translated, so the peers are the DNS Pods themselves and the ports are the ones they
listen on (OpenShift: 5353). An empty `to` allows those ports to any address.
*/}}
{{- define "vexa.dnsEgress" -}}
{{- $dns := .Values.networkPolicy.dns | default dict -}}
- ports:
  {{- range ($dns.ports | default (list 53)) }}
    - port: {{ . | int }}
      protocol: UDP
    - port: {{ . | int }}
      protocol: TCP
  {{- end }}
  {{- with $dns.to }}
  to:
    {{- toYaml . | nindent 4 }}
  {{- end }}
{{- end -}}

{{- define "vexa.seccompPodSecurityContext" -}}
{{- $p := (.Values.global.podSecurityContext | default dict).seccompProfile -}}
{{- if and $p (eq (include "vexa.securityContextDeliver" .) "true") -}}
securityContext:
  seccompProfile:
    {{- toYaml $p | nindent 4 }}
{{- end -}}
{{- end -}}

{{- define "vexa.containerSecurityContext" -}}
{{- if eq (include "vexa.securityContextDeliver" .) "true" -}}
{{- $sc := omit (.Values.global.securityContext | default dict) "deliver" -}}
securityContext:
  {{- toYaml $sc | nindent 2 }}
{{- end -}}
{{- end -}}

{{/* Connections (ADR-0040): the broker deploys with agent-api, never without it. */}}
{{- define "vexa.credentialBrokerEnabled" -}}
{{- if and .Values.agentApi.enabled .Values.credentialBroker.enabled -}}true{{- end -}}
{{- end -}}

{{/* Bot accounts (ADR-0049): meeting-api keeps saved signed-in browser profiles in the broker. */}}
{{- define "vexa.botAccountsEnabled" -}}
{{- if and (include "vexa.credentialBrokerEnabled" .) .Values.credentialBroker.botAccounts -}}true{{- end -}}
{{- end -}}

{{/* The Secret holding agent.key, human.key, git.key, bots.key, store.key (and google-client-secret). */}}
{{- define "vexa.credentialBrokerKeys" -}}
{{- .Values.credentialBroker.existingSecret | default (include "vexa.componentName" (list . "credential-broker-keys")) -}}
{{- end -}}

{{- define "vexa.credentialBrokerUrl" -}}
{{- printf "http://%s:%v" (include "vexa.componentName" (list . "credential-broker")) .Values.credentialBroker.service.port -}}
{{- end -}}

{{/* The OAuth callback the broker sends Google (credentialBroker.productRedirect). */}}
{{- define "vexa.credentialBrokerRedirect" -}}
{{- .Values.credentialBroker.productRedirect | default "" -}}
{{- end -}}

{{- /*
vexa.captureSignalDefault — VEXA_CAPTURE_SIGNAL_DEFAULT for admin-api and meeting-api, from
diagnostics.captureSignal: "true" or "false", nothing else. Default "false": a bot spawned by this
chart tapes no captured signal (raw audio, captions, speaker events) unless the operator turns it
on. A value that is neither stops the render rather than reaching a service that would refuse to
boot on it.
*/ -}}
{{- define "vexa.captureSignalDefault" -}}
{{- $raw := (.Values.diagnostics | default dict).captureSignal -}}
{{- $v := ternary "false" (toString $raw | lower) (kindIs "invalid" $raw) -}}
{{- if not (has $v (list "true" "false")) -}}
{{- fail (printf "diagnostics.captureSignal must be \"true\" or \"false\" (got %q)" (toString $raw)) -}}
{{- end -}}
{{- $v -}}
{{- end -}}

{{/*
The session store (ADR-0048). vexa.agentSessions resolves agentApi.sessions with defaults, nil-safe
for --reuse-values from a chart without the block; `active` is true only when the store's own scoped
key is named (the chart creates no bucket). The role's password Secret is generated once and kept.
*/}}
{{- define "vexa.agentSessions" -}}
{{- $a := (.Values.agentApi | default dict).sessions | default dict -}}
{{- $s3 := $a.s3 | default dict -}}
{{- $gen := include "vexa.componentName" (list . "agent-sessions-db") -}}
dbUser: {{ $a.dbUser | default "vexa_agent_sessions" | quote }}
dbSecret: {{ $a.existingSecret | default $gen | quote }}
dbSecretGenerated: {{ not $a.existingSecret }}
bucket: {{ $s3.bucket | default "vexa-sessions" | toString | trim | quote }}
existingSecret: {{ $s3.existingSecret | default "" | toString | trim | quote }}
accessKeyIdKey: {{ $s3.accessKeyIdKey | default "AWS_ACCESS_KEY_ID" | quote }}
secretAccessKeyKey: {{ $s3.secretAccessKeyKey | default "AWS_SECRET_ACCESS_KEY" | quote }}
active: {{ and .Values.agentApi.enabled (ne ($s3.existingSecret | default "" | toString | trim) "") }}
{{- end -}}

{{- define "vexa.agentSessions.validate" -}}
{{- $ss := include "vexa.agentSessions" . | fromYaml -}}
{{- if $ss.active -}}
{{- $s3 := include "vexa.s3" . | fromYaml -}}
{{- if eq $ss.bucket $s3.bucket -}}
{{- fail (printf "agentApi.sessions.s3.bucket is the recordings bucket (%s). The session store needs its own bucket on storage.s3's endpoint, reached with a key scoped to it (ADR-0048)." $s3.bucket) -}}
{{- end -}}
{{- if eq $ss.existingSecret $s3.existingSecret -}}
{{- fail "agentApi.sessions.s3.existingSecret names the recordings key Secret (storage.s3.existingSecret). The session store needs its own key pair, scoped to its own bucket (ADR-0048)." -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
People's photos (admin-api, UI 15g). The bytes live in storage.s3's endpoint and bucket under
person-photos/, signed with admin-api's OWN key (adminApi.photos.existingSecret), scoped by the
operator to <bucket>/person-photos/* — never the recordings key. `active` only when that key is named
and the store is configured; otherwise there are no photos (initials). Nil-safe for --reuse-values.
*/}}
{{- define "vexa.adminPhotos" -}}
{{- $p := (.Values.adminApi | default dict).photos | default dict -}}
{{- $s3 := include "vexa.s3" . | fromYaml -}}
{{- $sec := $p.existingSecret | default "" | toString | trim -}}
existingSecret: {{ $sec | quote }}
accessKeyIdKey: {{ $p.accessKeyIdKey | default "AWS_ACCESS_KEY_ID" | quote }}
secretAccessKeyKey: {{ $p.secretAccessKeyKey | default "AWS_SECRET_ACCESS_KEY" | quote }}
active: {{ and .Values.meetingApi.enabled (ne ($s3.existingSecret | default "" | toString) "") (ne $sec "") }}
{{- end -}}

{{- define "vexa.adminPhotos.validate" -}}
{{- $p := include "vexa.adminPhotos" . | fromYaml -}}
{{- $s3 := include "vexa.s3" . | fromYaml -}}
{{- if and $p.existingSecret (eq $p.existingSecret ($s3.existingSecret | default "" | toString)) -}}
{{- fail "adminApi.photos.existingSecret names the recordings key Secret (storage.s3.existingSecret). admin-api's photos need their own key pair, scoped to <bucket>/person-photos/* (list, get, put, delete)." -}}
{{- end -}}
{{- end -}}

{{/*
Corporate TLS inspection: global.extraCA (a ConfigMap OR a Secret holding the PEM root CA, under
`key`). When set, every Vexa workload Pod — the chart's Deployments and Jobs, and through the runtime
(RUNTIME_K8S_EXTRA_CA) every bot and agent worker Pod it spawns — gets:
  * the PEM mounted read-only at /etc/vexa/extra-ca/ca.crt;
  * an init container that writes the image's system bundle plus that PEM into an emptyDir,
    mounted read-only at /etc/vexa/ca-bundle/ca-bundle.crt (no root, no writable root filesystem);
  * SSL_CERT_FILE, REQUESTS_CA_BUNDLE, CURL_CA_BUNDLE and GIT_SSL_CAINFO pointing at that bundle,
    NODE_EXTRA_CA_CERTS and VEXA_EXTRA_CA_FILE at the PEM (the bot imports it into Chromium's NSS
    store at start), and AWS_CA_BUNDLE at the bundle unless storage.s3.caBundle names S3's own CA.
Unset renders nothing: every helper below is empty, so the chart is byte-identical.
Call with the root context. vexa.extraCA.mounts / .env / .volumes / .initContainer emit LIST ITEMS
(no key) at column 0; indent them with nindent where they are included.
*/}}
{{- define "vexa.extraCA" -}}
{{- $c := (.Values.global | default dict).extraCA | default dict -}}
configMap: {{ $c.configMap | default "" | toString | trim | quote }}
secret: {{ $c.secret | default "" | toString | trim | quote }}
key: {{ $c.key | default "ca.crt" | toString | trim | quote }}
{{- end -}}

{{- define "vexa.extraCA.enabled" -}}
{{- $c := include "vexa.extraCA" . | fromYaml -}}
{{- if and $c.configMap $c.secret -}}
{{- fail "global.extraCA: name a configMap or a secret, not both" -}}
{{- end -}}
{{- if or $c.configMap $c.secret -}}true{{- end -}}
{{- end -}}

{{/* AWS_CA_BUNDLE only when S3 has no CA of its own (that one is set through the client config,
which an AWS_CA_BUNDLE in the environment would override). */}}
{{- define "vexa.extraCA.aws" -}}
{{- $s3 := include "vexa.s3" . | fromYaml -}}
{{- if not (or $s3.caConfigMap $s3.caSecret) -}}true{{- end -}}
{{- end -}}

{{/* The JSON the runtime reads (RUNTIME_K8S_EXTRA_CA) to give every spawned Pod the same. */}}
{{- define "vexa.extraCA.runtimeJson" -}}
{{- $c := include "vexa.extraCA" . | fromYaml -}}
{{- dict "configMap" $c.configMap "secret" $c.secret "key" $c.key "awsCaBundle" (eq (include "vexa.extraCA.aws" .) "true") | toJson -}}
{{- end -}}

{{- define "vexa.extraCA.volumes" -}}
{{- if include "vexa.extraCA.enabled" . -}}
{{- $c := include "vexa.extraCA" . | fromYaml }}
- name: vexa-extra-ca
  {{- if $c.configMap }}
  configMap:
    name: {{ $c.configMap | quote }}
  {{- else }}
  secret:
    secretName: {{ $c.secret | quote }}
  {{- end }}
    defaultMode: 0444
    items:
      - { key: {{ $c.key | quote }}, path: ca.crt }
- name: vexa-ca-bundle
  emptyDir:
    sizeLimit: 8Mi
{{- end -}}
{{- end -}}

{{- define "vexa.extraCA.mounts" -}}
{{- if include "vexa.extraCA.enabled" . }}
- name: vexa-extra-ca
  mountPath: /etc/vexa/extra-ca
  readOnly: true
- name: vexa-ca-bundle
  mountPath: /etc/vexa/ca-bundle
  readOnly: true
{{- end -}}
{{- end -}}

{{- define "vexa.extraCA.env" -}}
{{- if include "vexa.extraCA.enabled" . }}
- name: SSL_CERT_FILE
  value: /etc/vexa/ca-bundle/ca-bundle.crt
- name: REQUESTS_CA_BUNDLE
  value: /etc/vexa/ca-bundle/ca-bundle.crt
- name: CURL_CA_BUNDLE
  value: /etc/vexa/ca-bundle/ca-bundle.crt
- name: GIT_SSL_CAINFO
  value: /etc/vexa/ca-bundle/ca-bundle.crt
- name: NODE_EXTRA_CA_CERTS
  value: /etc/vexa/extra-ca/ca.crt
- name: VEXA_EXTRA_CA_FILE
  value: /etc/vexa/extra-ca/ca.crt
{{- if include "vexa.extraCA.aws" . }}
- name: AWS_CA_BUNDLE
  value: /etc/vexa/ca-bundle/ca-bundle.crt
{{- end }}
{{- end -}}
{{- end -}}

{{/* The bundle writer. Its image is global.extraCA.image, else the runtime image (Debian, has the
system bundle and a shell). It runs as whatever uid the platform assigns and writes only the
emptyDir. A PEM with no certificate in it stops the Pod rather than starting it without the CA. */}}
{{- define "vexa.extraCA.script" -}}
set -eu
out=/etc/vexa/ca-bundle/ca-bundle.crt
grep -q 'BEGIN CERTIFICATE' /etc/vexa/extra-ca/ca.crt || { echo 'global.extraCA: the key holds no PEM certificate' >&2; exit 1; }
: > "$out"
for f in /etc/ssl/certs/ca-certificates.crt /etc/pki/tls/certs/ca-bundle.crt /etc/ssl/cert.pem; do
  if [ -s "$f" ]; then cat "$f" >> "$out"; echo >> "$out"; break; fi
done
cat /etc/vexa/extra-ca/ca.crt >> "$out"
echo "ca-bundle: $(grep -c 'BEGIN CERTIFICATE' "$out") certificates"
{{- end -}}

{{- define "vexa.extraCA.initContainer" -}}
{{- if include "vexa.extraCA.enabled" . -}}
{{- $c := (.Values.global | default dict).extraCA | default dict }}
- name: vexa-ca-bundle
  {{- include "vexa.containerSecurityContext" . | nindent 2 }}
  image: {{ $c.image | default (include "vexa.imageRef" (dict "root" . "image" .Values.runtime.image "useGlobalTag" true)) | quote }}
  imagePullPolicy: {{ .Values.global.imagePullPolicy }}
  command: ["/bin/sh", "-c", {{ include "vexa.extraCA.script" . | quote }}]
  volumeMounts:
    - name: vexa-extra-ca
      mountPath: /etc/vexa/extra-ca
      readOnly: true
    - name: vexa-ca-bundle
      mountPath: /etc/vexa/ca-bundle
  resources:
    {{- toYaml ($c.resources | default (dict "requests" (dict "cpu" "10m" "memory" "16Mi") "limits" (dict "cpu" "100m" "memory" "64Mi"))) | nindent 4 }}
{{- end -}}
{{- end -}}

{{/*
vexa.checksum — the value of a pod template's `checksum/<name>` annotation, so `helm upgrade` rolls
the Pods when an operator changes a value they read from a chart-rendered Secret or ConfigMap (env
from a Secret is read once, at container start). Argument: (list $root <value>...).

Only operator-supplied VALUES are hashed, never rendered Secret data: a generated secret is random in
a `helm template` render and kept by lookup across an upgrade, so hashing it would roll every Pod on
every GitOps render, and roll nothing a real upgrade changed. Every hash mixes in
secrets.internalApiSecret (required, 32+ bytes), so an annotation — readable by anyone who can read
Pods — is no oracle for a short value. A Secret the operator brings (secrets.existingSecretName,
*.existingSecret) is not the chart's to watch: roll the Pods when you change it.
*/}}
{{- define "vexa.checksum" -}}
{{- $root := first . -}}
{{- toJson (list ($root.Values.secrets.internalApiSecret | default "") (rest .)) | sha256sum -}}
{{- end -}}
