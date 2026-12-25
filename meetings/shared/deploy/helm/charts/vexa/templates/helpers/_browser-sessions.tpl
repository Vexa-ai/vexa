{{- /*
The sign-in browser: the one runtime-spawned workload another service dials. meeting-api relays a person's
view of it from port 6080, so on Kubernetes it needs a name in cluster DNS (a headless Service the runtime
puts the Pod under) and a way in from meeting-api. Both exist only while bot accounts can be used.
*/}}

{{- /* "true" when VEXA_FEATURES switches `browser_bots` on, by the services' own rules: empty is off, `all`
switches every feature on, a name switches that one on, and a later `-name` takes it back. */}}
{{- define "vexa.browserBotsOn" -}}
{{- $on := false -}}
{{- range $raw := splitList "," (.Values.features | default "" | toString) -}}
{{- $t := $raw | trim | lower -}}
{{- if $t -}}
{{- $value := not (hasPrefix "-" $t) -}}
{{- $t = regexReplaceAll "^[-+]+" $t "" | trim -}}
{{- if has $t (list "all" "browser_bots") -}}{{- $on = $value -}}{{- end -}}
{{- end -}}
{{- end -}}
{{- if $on -}}true{{- end -}}
{{- end -}}

{{- /* "true" when a sign-in browser can be opened here: the Kubernetes runtime runs, bot accounts are kept in
the broker, and `browser_bots` is on. */}}
{{- define "vexa.browserSessionsOn" -}}
{{- if and .Values.runtime.enabled (eq (include "vexa.runtimeBackend" .) "k8s") (include "vexa.botAccountsEnabled" .) (include "vexa.browserBotsOn" .) -}}true{{- end -}}
{{- end -}}

{{- /* The headless Service the sign-in browser Pods are published under (the runtime's
RUNTIME_BROWSER_SESSION_SUBDOMAIN, and the label value it selects on). */}}
{{- define "vexa.browserSessionsService" -}}
{{- include "vexa.componentName" (list . "bs") -}}
{{- end -}}

{{- /* The port the sign-in browser serves its screen's web client and stream on. */}}
{{- define "vexa.browserSessionsPort" -}}6080{{- end -}}
