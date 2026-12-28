{{- /* object names and the instance label: .Values.fullname, else the release name (a standalone install is unchanged).
       Vendored into another chart (whose release name is that chart's), fullname keeps every name, selector and label the core's own. */ -}}
{{- define "brain.fullname" -}}
{{ .Values.fullname | default .Release.Name }}
{{- end -}}
{{- define "brain.labels" -}}
app.kubernetes.io/name: brain
app.kubernetes.io/instance: {{ include "brain.fullname" . }}
{{- end -}}
{{- /* image.digest (sha256:<64 hex>) pins the image by digest and wins over the tag; anything else there stops the render */ -}}
{{- define "brain.image" -}}
{{- if .Values.image.digest -}}
{{- if not (regexMatch "^sha256:[0-9a-f]{64}$" (toString .Values.image.digest)) }}{{ fail "image.digest: sha256:<64 hex> of the pushed image" }}{{ end -}}
{{ .Values.image.repository }}@{{ .Values.image.digest }}
{{- else -}}
{{ .Values.image.repository }}:{{ required "image.tag is required" .Values.image.tag }}
{{- end -}}
{{- end -}}
{{- define "brain.secCtx" -}}
securityContext: {runAsNonRoot: true, runAsUser: 10001, runAsGroup: 10001, allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}, seccompProfile: {type: RuntimeDefault}}
{{- end -}}

{{- /* the operator's id: migrate prints it at a fresh install, so it is empty until the release after that one */ -}}
{{- define "brain.operator" -}}{{ .Values.api.operator | default .Values.migrate.firstAdmin }}{{- end }}

{{- /* every pod: pull secrets (image.pullSecrets) and the pod-level security context the namespace asks for */ -}}
{{- define "brain.podCommon" -}}
securityContext: {runAsNonRoot: true, runAsUser: 10001, seccompProfile: {type: RuntimeDefault}}
{{ include "brain.podRest" . }}
{{- end -}}
{{- /* the pooler's pod: the same, plus fsGroup so its 0440 auth files (Secret) are readable by the pooler's group only */ -}}
{{- define "brain.podCommonPooler" -}}
securityContext: {runAsNonRoot: true, runAsUser: 10001, runAsGroup: 10001, fsGroup: 10001, seccompProfile: {type: RuntimeDefault}}
{{ include "brain.podRest" . }}
{{- end -}}
{{- define "brain.podRest" -}}
automountServiceAccountToken: false   # no pod of the core talks to the Kubernetes API
{{- with .Values.placement.nodes }}
affinity: {nodeAffinity: {requiredDuringSchedulingIgnoredDuringExecution: {nodeSelectorTerms: [{matchExpressions: [{key: kubernetes.io/hostname, operator: In, values: {{ toJson . }}}]}]}}}
{{- end }}
{{- with .Values.image.pullSecrets }}
imagePullSecrets:
{{- range . }}
- {name: {{ . | quote }}}
{{- end }}
{{- end }}
{{- end -}}
{{- /* the database's CA (secrets.dbCa): libpq reads PGSSLMODE / PGSSLROOTCERT, so every DSN verifies the server, unchanged */ -}}
{{- define "brain.dbcaEnv" -}}
{{- if .Values.secrets.dbCa.name }}
- {name: PGSSLMODE, value: verify-full}
- {name: PGSSLROOTCERT, value: /keys/dbca/{{ .Values.secrets.dbCa.key }}}
{{- end }}
{{- end -}}
{{- define "brain.dbcaMount" -}}
{{- if .Values.secrets.dbCa.name }}
- {name: dbca, mountPath: /keys/dbca, readOnly: true}
{{- end }}
{{- end -}}
{{- define "brain.dbcaVolume" -}}
{{- if .Values.secrets.dbCa.name }}
- {name: dbca, secret: {secretName: {{ .Values.secrets.dbCa.name | quote }}}}
{{- end }}
{{- end -}}

{{- /* brain-pooler's pgbouncer.ini (templates/pooler.yaml): one definition, used by the ConfigMap and by the pod's checksum */ -}}
{{- define "brain.poolerIni" -}}
{{- $p := .Values.pooler -}}
[databases]
{{ $p.server.dbname }} = host={{ required "pooler.server.host" $p.server.host }} port={{ $p.server.port }} dbname={{ $p.server.dbname }}
[pgbouncer]
listen_addr = 0.0.0.0
listen_port = {{ $p.port }}
unix_socket_dir =
pool_mode = transaction
auth_type = scram-sha-256
auth_file = /etc/pgbouncer/auth/{{ $p.authSecret.userlistKey }}
; the server side: core_app only, at most poolSize connections from this pod whatever the clients do
default_pool_size = {{ $p.poolSize }}
min_pool_size = 0
reserve_pool_size = 0
max_db_connections = {{ $p.poolSize }}
max_user_connections = {{ $p.poolSize }}
max_client_conn = {{ $p.maxClientConn }}
; the API prepares every statement (core/api/server/app.py prepare_threshold 0): tracked per server connection
max_prepared_statements = {{ $p.maxPreparedStatements }}
; a client waits for a server connection at most this long, like the API pool's own timeout (30 s), then gets an error
query_wait_timeout = {{ $p.queryWaitTimeout }}
server_idle_timeout = 60
server_lifetime = 3600
server_connect_timeout = 5
server_login_retry = 1
ignore_startup_parameters = extra_float_digits
log_connections = 0
log_disconnections = 0
log_pooler_errors = 1
stats_period = 60
{{- if .Values.secrets.dbCa.name }}
server_tls_sslmode = verify-full
server_tls_ca_file = /keys/dbca/{{ .Values.secrets.dbCa.key }}
{{- else }}
{{- if not (has (toString $p.server.sslmode) (list "verify-full" "verify-ca")) }}{{ fail "pooler.server.sslmode: verify-full or verify-ca (the pooler always verifies the database)" }}{{ end }}
server_tls_sslmode = {{ $p.server.sslmode }}
{{- end }}
; the in-cluster hop is TLS too: brain-api verifies this pod's certificate (verify-full, name brain-pooler, pooler.authSecret's CA)
client_tls_sslmode = require
client_tls_key_file = /etc/pgbouncer/auth/{{ $p.authSecret.tlsKeyKey }}
client_tls_cert_file = /etc/pgbouncer/auth/{{ $p.authSecret.tlsCertKey }}
{{- end -}}
{{- define "brain.poolerImage" -}}
{{- $i := .Values.pooler.image }}
{{- if $i.digest -}}
{{- if not (regexMatch "^sha256:[0-9a-f]{64}$" (toString $i.digest)) }}{{ fail "pooler.image.digest: sha256:<64 hex> of the pushed image" }}{{ end -}}
{{ $i.repository }}@{{ $i.digest }}
{{- else -}}
{{ $i.repository }}:{{ required "pooler.image.tag is required" $i.tag }}
{{- end -}}
{{- end -}}
{{- /* brain-api's database TLS: direct, the server's CA (secrets.dbCa); with the pooler on, brain-api talks only to brain-pooler and
       verifies IT (verify-full on the name brain-pooler) with the pooler's CA from pooler.authSecret: every hop stays verify-full */ -}}
{{- define "brain.apiDbTlsEnv" -}}
{{- if include "brain.viaPooler" . }}
- {name: PGSSLMODE, value: verify-full}
- {name: PGSSLROOTCERT, value: /keys/poolerca/{{ .Values.pooler.authSecret.caKey }}}
{{- else }}
{{- include "brain.dbcaEnv" . }}
{{- end }}
{{- end -}}
{{- define "brain.apiDbTlsMount" -}}
{{- if include "brain.viaPooler" . }}
- {name: poolerca, mountPath: /keys/poolerca, readOnly: true}
{{- if include "brain.listenDirect" . }}
{{- include "brain.dbcaMount" . }}
{{- end }}
{{- else }}
{{- include "brain.dbcaMount" . }}
{{- end }}
{{- end -}}
{{- define "brain.apiDbTlsVolume" -}}
{{- if include "brain.viaPooler" . }}
- {name: poolerca, secret: {secretName: {{ .Values.pooler.authSecret.name | quote }}, items: [{key: {{ .Values.pooler.authSecret.caKey }}, path: {{ .Values.pooler.authSecret.caKey }}}]}}
{{- if include "brain.listenDirect" . }}
{{- include "brain.dbcaVolume" . }}
{{- end }}
{{- else }}
{{- include "brain.dbcaVolume" . }}
{{- end }}
{{- end -}}
{{- /* brain-api goes through the pooler: pooler.enabled and pooler.apiVia pooler or pooler-only ("true"/"") ; apiVia, the switch in
       three steps (values.yaml § pooler): direct (the pooler stands up, unused) -> pooler (brain-api moves, its direct
       database egress kept for the old pods) -> pooler-only (the direct egress closed). Rollback walks them backwards. */ -}}
{{- define "brain.viaPooler" -}}
{{- if .Values.pooler.enabled -}}
{{- if not (has (toString .Values.pooler.apiVia) (list "direct" "pooler" "pooler-only")) }}{{ fail "pooler.apiVia: direct, pooler or pooler-only" }}{{ end -}}
{{- if ne (toString .Values.pooler.apiVia) "direct" }}true{{ end -}}
{{- end -}}
{{- end -}}
{{- /* brain-api's PriorityClass (priority.enabled): cluster-scoped, so the namespace is in the name */ -}}
{{- define "brain.priorityClass" -}}
{{ include "brain.fullname" . }}-yield-{{ .Release.Namespace }}
{{- end -}}

{{- /* pool-leader B: brain-api through the pooler with its change listener (and so the worker's session lock, core/api/stream/listener.py)
       on a direct core_app connection of its own: pooler.listenDirect and brain.viaPooler ("true"/""). It needs the database's CA
       (secrets.dbCa) and the direct egress, so never with apiVia pooler-only. */ -}}
{{- define "brain.listenDirect" -}}
{{- if and (include "brain.viaPooler" .) .Values.pooler.listenDirect -}}
{{- if eq (toString .Values.pooler.apiVia) "pooler-only" }}{{ fail "pooler.listenDirect needs the direct database egress: apiVia pooler, not pooler-only" }}{{ end -}}
{{- $_ := required "pooler.listenDirect: secrets.dbCa.name (the database's CA)" .Values.secrets.dbCa.name -}}
true
{{- end -}}
{{- end -}}

{{- /* what brain/edge asks of a deployment (its README), from the values */ -}}
{{- define "brain.edgeSettings" -}}
{{- $core := printf "%s-api.%s.svc.cluster.local" (include "brain.fullname" .) .Release.Namespace -}}
EDGE_HOST: {{ .Values.edge.host | quote }}
EDGE_CORE: "{{ $core }}:{{ .Values.api.port }}"
EDGE_CONNECTIONS: {{ ternary "on" "off" .Values.broker.enabled | quote }}
EDGE_BROKER: "{{ include "brain.fullname" . }}-broker.{{ .Release.Namespace }}.svc.cluster.local:8100"
EDGE_CONFIRM: {{ ternary "on" "off" .Values.confirm.enabled | quote }}
EDGE_CONFIRM_HOST: {{ .Values.confirm.host | default "confirm.example.test" | quote }}
EDGE_CORE_CONFIRM: "{{ $core }}:{{ .Values.confirm.port }}"
EDGE_PUBLISHED: {{ ternary "on" "off" .Values.webapp.enabled | quote }}
EDGE_CORE_WEB: "{{ $core }}:{{ .Values.webapp.port }}"
EDGE_PAGES: {{ ternary "on" "off" .Values.pages.enabled | quote }}
EDGE_PAGES_HOST: {{ .Values.pages.host | default "pages.example.test" | quote }}
EDGE_PAGES_CERTIFICATE: /certificates/pages.crt
EDGE_PAGES_KEY: /certificates/pages.key
EDGE_CERTIFICATES: {{ ternary "local" "public" .Values.edge.localCerts | quote }}
EDGE_MAX_BODY: {{ .Values.edge.maxBody | quote }}
EDGE_HEADER_TIMEOUT: {{ .Values.edge.headerTimeout | quote }}
{{- end }}
