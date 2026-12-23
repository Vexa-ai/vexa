{{/*
Three keys that running bots depend on, one use each: MEETING_TOKEN_SECRET signs the token each bot
carries, BOT_REDIS_PASSWORD_SECRET derives each bot's Redis password, RUNTIME_CALLBACK_SECRET signs
the runtime's events to meeting-api. Earlier releases used ADMIN_API_TOKEN for the first two and
RUNTIME_API_TOKEN for the third. An upgrade keeps those values unless the operator gives others, so
a bot that is in a meeting goes on through the upgrade and through the way back.
*/}}

{{/*
vexa.botKey — the value of one key, for the chart's own Secret. Takes a dict:
  given         the operator's value for this key
  live          what the release's Secret holds for it
  liveEarlier   what the release's Secret holds for the key earlier releases used
  givenEarlier  the operator's value for that earlier key (a render without a cluster cannot look a
                Secret up; following it keeps the value the same from render to render)
A new install that gives none of them gets a value of its own.
*/}}
{{- define "vexa.botKey" -}}
{{- coalesce .given .live .liveEarlier .givenEarlier (randAlphaNum 64) -}}
{{- end -}}

{{/*
vexa.botKeyName — the key of the Secret one of the three is read from: (list $ "meetingToken").
The chart's own Secret names it by its variable. An operator's Secret (secrets.existingSecretName)
is read at secrets.existingSecretKeys, which names today's keys until the operator names others.
*/}}
{{- define "vexa.botKeyName" -}}
{{- $root := index . 0 -}}
{{- $which := index . 1 -}}
{{- $own := dict "meetingToken" "MEETING_TOKEN_SECRET" "botRedisPassword" "BOT_REDIS_PASSWORD_SECRET" "runtimeCallback" "RUNTIME_CALLBACK_SECRET" -}}
{{- $earlier := dict "meetingToken" "ADMIN_API_TOKEN" "botRedisPassword" "ADMIN_API_TOKEN" "runtimeCallback" "RUNTIME_API_TOKEN" -}}
{{- if $root.Values.secrets.existingSecretName -}}
{{- get ($root.Values.secrets.existingSecretKeys | default dict) $which | default (get $earlier $which) -}}
{{- else -}}
{{- get $own $which -}}
{{- end -}}
{{- end -}}
