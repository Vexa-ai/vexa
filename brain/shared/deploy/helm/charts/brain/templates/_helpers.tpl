{{- /* What more than one template says: names, labels, images, the pods' common settings, the database's certificate, and how many connections there are. */ -}}
{{- define "brain.fullname" -}}
{{ .Values.fullname | default .Release.Name }}
{{- end -}}
{{- define "brain.labels" -}}
app.kubernetes.io/name: brain
app.kubernetes.io/instance: {{ include "brain.fullname" . }}
{{- end -}}
{{- /* an image by digest or by tag: (list <what values call it> <its values>) */ -}}
{{- define "brain.imageOf" -}}
{{- $what := index . 0 }}{{ $i := index . 1 -}}
{{- if $i.digest -}}
{{- if not (regexMatch "^sha256:[0-9a-f]{64}$" (toString $i.digest)) }}{{ fail (printf "%s.digest: sha256:<64 hex> of the pushed image" $what) }}{{ end -}}
{{ $i.repository }}@{{ $i.digest }}
{{- else -}}
{{ $i.repository }}:{{ required (printf "%s.tag: which image" $what) $i.tag }}
{{- end -}}
{{- end -}}
{{- define "brain.image" -}}{{ include "brain.imageOf" (list "image" .Values.image) }}{{- end -}}

{{- /* where people open the brain */ -}}
{{- define "brain.origin" -}}
{{- if .Values.api.origin }}{{ .Values.api.origin }}{{ else if .Values.edge.enabled }}https://{{ required "edge.host: the name people open" .Values.edge.host }}{{ else }}{{ fail "api.origin: with Edge off, the https origin people open" }}{{ end -}}
{{- end -}}

{{- /* the pods of this release's jobs, as a selector */ -}}
{{- define "brain.jobs" -}}
{matchExpressions: [{key: job-name, operator: Exists}, {key: app.kubernetes.io/instance, operator: In, values: [{{ include "brain.fullname" . | quote }}]}]}
{{- end -}}

{{- /* the API's ports are the image's own: the main host, pages and published sites, the confirm page */ -}}
{{- define "brain.port" -}}8080{{- end -}}{{- /* as in core/api/server/start.py#PORTS/main */ -}}
{{- define "brain.portPages" -}}8081{{- end -}}{{- /* as in core/api/server/start.py#PORTS/pages */ -}}
{{- define "brain.portConfirm" -}}8082{{- end -}}{{- /* as in core/api/server/start.py#PORTS/confirm */ -}}
{{- define "brain.portBroker" -}}8100{{- end -}}

{{- /* How many connections core_app may hold: what the API opens when it is full, with the one copy more that a release brings before it takes an old
       one away. A copy opens its pool and two beside it, one that hears of changes and one that says which copy leads. With the pooler, what its pods
       open comes on top: while the API moves over, some copies still go straight. */ -}}
{{- define "brain.appConnections" -}}
{{- $n := mul (add (int .Values.api.replicas) 1) (add (int .Values.api.poolMax) 2) -}}
{{- if .Values.pooler.enabled }}{{ $n = add $n (mul (add (int .Values.pooler.replicas) 1) (int .Values.pooler.poolSize)) }}{{ end -}}
{{ $n }}
{{- end -}}

{{- /* a whole NetworkPolicy peer list: public addresses, and nothing of the cluster or the network around it */ -}}
{{- define "brain.public" -}}
[{ipBlock: {cidr: 0.0.0.0/0, except: [10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 127.0.0.0/8, 169.254.0.0/16, 100.64.0.0/10, 0.0.0.0/8]}}]
{{- end -}}
{{- /* egress rules every pod with a policy has: names are looked up at any DNS of the cluster */ -}}
{{- define "brain.egressDns" -}}
- to: [{namespaceSelector: {}}]
  ports: [{port: 53, protocol: UDP}, {port: 53, protocol: TCP}]
{{- end -}}
{{- define "brain.egressDb" -}}
{{- $n := .Values.networkPolicy -}}
{{- if $n.dbCidr }}
{{- if or (not (regexMatch "^((25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])\\.){3}(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])/32$" (toString $n.dbCidr))) (eq (toString $n.dbCidr) "0.0.0.0/32") }}{{ fail "networkPolicy.dbCidr: one IPv4 address, as /32" }}{{ end -}}
- to: [{ipBlock: {cidr: {{ $n.dbCidr | quote }}}}]
  ports: [{port: {{ $n.dbPort }}, protocol: TCP}]
{{- else -}}
- ports: [{port: {{ $n.dbPort }}, protocol: TCP}]
{{- end -}}
{{- end -}}
{{- /* one component of this release, as a NetworkPolicy peer or a selector: (list . "api") */ -}}
{{- define "brain.pods" -}}
{matchLabels: {app.kubernetes.io/instance: {{ include "brain.fullname" (index . 0) }}, app.kubernetes.io/component: {{ (index . 0).Values.componentPrefix }}{{ index . 1 }}}}
{{- end -}}
{{- define "brain.secCtx" -}}
securityContext: {runAsNonRoot: true, runAsUser: 10001, runAsGroup: 10001, allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}, seccompProfile: {type: RuntimeDefault}}
{{- end -}}

{{- /* every pod: pull secrets (image.pullSecrets) and the pod-level security context the namespace asks for */ -}}
{{- define "brain.podCommon" -}}
securityContext: {runAsNonRoot: true, runAsUser: 10001, seccompProfile: {type: RuntimeDefault}}
{{ include "brain.podRest" . }}
{{- include "brain.nodesOfTheDatabase" . }}
{{- end -}}
{{- /* the pooler's pod: the same, plus fsGroup so its 0440 auth files (Secret) are readable by the pooler's group only */ -}}
{{- define "brain.podCommonPooler" -}}
securityContext: {runAsNonRoot: true, runAsUser: 10001, runAsGroup: 10001, fsGroup: 10001, seccompProfile: {type: RuntimeDefault}}
{{ include "brain.podRest" . }}
{{- include "brain.nodesOfTheDatabase" . }}
{{- end -}}
{{- /* the machines a pod may stand on: those that placement.nodes names, for whatever reaches the database */ -}}
{{- define "brain.nodesOfTheDatabase" -}}
{{- with .Values.placement.nodes }}
affinity: {nodeAffinity: {requiredDuringSchedulingIgnoredDuringExecution: {nodeSelectorTerms: [{matchExpressions: [{key: kubernetes.io/hostname, operator: In, values: {{ toJson . }}}]}]}}}
{{- end }}
{{- end -}}
{{- /* what every pod of the chart has, the Broker's and Edge's too */ -}}
{{- define "brain.podRest" -}}
automountServiceAccountToken: false   # none of our pods talks to the Kubernetes API
{{- with .Values.placement.nodeSelector }}
nodeSelector: {{ toJson . }}
{{- end }}
{{- with .Values.placement.tolerations }}
tolerations: {{ toJson . }}
{{- end }}
{{- with .Values.image.pullSecrets }}
imagePullSecrets:
{{- range . }}
- {name: {{ . | quote }}}
{{- end }}
{{- end }}
{{- end -}}
{{- /* the database's CA (secrets.dbCa): with these two every connection checks the server by name, and what a connection string says itself goes first */ -}}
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

{{- /* the pooler's pgbouncer.ini, used by its ConfigMap and by the mark on its pods */ -}}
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
; the API prepares its statements: PgBouncer keeps track of them for each connection to the server
max_prepared_statements = {{ $p.maxPreparedStatements }}
; a client waits this long at most for a connection to the server, then it gets an error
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
; the way inside the cluster is encrypted too, and the API checks this pod's certificate
client_tls_sslmode = require
client_tls_key_file = /etc/pgbouncer/auth/{{ $p.authSecret.tlsKeyKey }}
client_tls_cert_file = /etc/pgbouncer/auth/{{ $p.authSecret.tlsCertKey }}
{{- end -}}
{{- /* the API goes through the pooler: "true" or nothing */ -}}
{{- define "brain.throughPooler" -}}
{{- if .Values.pooler.used -}}
{{- if not .Values.pooler.enabled }}{{ fail "pooler.used: needs pooler.enabled, and one release before it in which the pooler already runs" }}{{ end -}}
true
{{- end -}}
{{- end -}}

{{- /* one entry of the two Secrets as a setting: (list <setting> <Secret> <entry>) */ -}}
{{- define "brain.fromSecret" -}}
- name: {{ index . 0 }}
  valueFrom: {secretKeyRef: {name: {{ index . 1 | quote }}, key: {{ index . 2 | quote }}}}
{{- end -}}

{{- /* what brain/edge asks of a deployment (its README), from the values */ -}}
{{- define "brain.edgeSettings" -}}
{{- $core := printf "%s-api.%s.svc.cluster.local" (include "brain.fullname" .) .Release.Namespace -}}
EDGE_HOST: {{ .Values.edge.host | quote }}
EDGE_PROXY: {{ join " " .Values.edge.proxy | default "0.0.0.0/32" | quote }}
EDGE_CORE: "{{ $core }}:{{ include "brain.port" . }}"
EDGE_CONNECTIONS: {{ ternary "on" "off" .Values.broker.enabled | quote }}
EDGE_BROKER: "{{ include "brain.fullname" . }}-broker.{{ .Release.Namespace }}.svc.cluster.local:{{ include "brain.portBroker" . }}"
EDGE_CONFIRM: {{ ternary "on" "off" .Values.confirm.enabled | quote }}
EDGE_CONFIRM_HOST: {{ .Values.confirm.host | default "confirm.example.test" | quote }}
EDGE_CORE_CONFIRM: "{{ $core }}:{{ include "brain.portConfirm" . }}"
EDGE_PUBLISHED: {{ ternary "on" "off" .Values.published.enabled | quote }}
EDGE_CORE_WEB: "{{ $core }}:{{ include "brain.portPages" . }}"
EDGE_PAGES: {{ ternary "on" "off" .Values.pages.enabled | quote }}
EDGE_PAGES_HOST: {{ .Values.pages.host | default "pages.example.test" | quote }}
EDGE_CERTIFICATES: {{ ternary "local" "public" .Values.edge.localCerts | quote }}
{{- end }}
