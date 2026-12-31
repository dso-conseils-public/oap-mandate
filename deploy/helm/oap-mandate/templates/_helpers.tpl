{{- define "mandate.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "mandate.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else if contains (include "mandate.name" .) .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name (include "mandate.name" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "mandate.selector" -}}
app.kubernetes.io/name: {{ include "mandate.name" . | quote }}
app.kubernetes.io/instance: {{ .Release.Name | quote }}
{{- end -}}

{{- define "mandate.labels" -}}
{{ include "mandate.selector" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service | quote }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | quote }}
{{- end -}}

{{- define "mandate.image" -}}
{{- $repository := required "image.repository est obligatoire" .Values.image.repository -}}
{{- if .Values.image.digest -}}
{{- printf "%s@%s" $repository .Values.image.digest -}}
{{- else -}}
{{- printf "%s:%s" $repository (default .Chart.AppVersion .Values.image.tag) -}}
{{- end -}}
{{- end -}}

{{/* Clés du Secret créé par le chart (vide si aucune valeur fournie). */}}
{{- define "mandate.secretData" -}}
{{- $data := dict -}}
{{- with .Values.secret.adminUsername }}{{ $_ := set $data "admin-username" . }}{{ end -}}
{{- with .Values.secret.adminPassword }}{{ $_ := set $data "admin-password" . }}{{ end -}}
{{- with .Values.secret.adminPasswordHash }}{{ $_ := set $data "admin-password-hash" . }}{{ end -}}
{{- with .Values.secret.vcfaRefreshToken }}{{ $_ := set $data "vcfa-refresh-token" . }}{{ end -}}
{{- with .Values.secret.sessionSecret }}{{ $_ := set $data "session-secret" . }}{{ end -}}
{{- if $data }}{{ toYaml $data }}{{ end -}}
{{- end -}}

{{- define "mandate.createSecret" -}}
{{- if and .Values.secret.create (not .Values.secret.existingSecret) (include "mandate.secretData" .) -}}true{{- end -}}
{{- end -}}

{{/* Nom du Secret lu par le pod : existant, créé par le chart, ou à créer manuellement (référence facultative). */}}
{{- define "mandate.secretName" -}}
{{- default (include "mandate.fullname" .) .Values.secret.existingSecret -}}
{{- end -}}

{{- define "mandate.createConfigMap" -}}
{{- if and .Values.configMap.create (not .Values.configMap.existingConfigMap) (or (not .Values.persistence.existingClaim) .Values.configuration) -}}true{{- end -}}
{{- end -}}

{{- define "mandate.useConfigMap" -}}
{{- if or (include "mandate.createConfigMap" .) .Values.configMap.existingConfigMap -}}true{{- end -}}
{{- end -}}

{{- define "mandate.configMapName" -}}
{{- default (printf "%s-config" (include "mandate.fullname" .)) .Values.configMap.existingConfigMap -}}
{{- end -}}

{{- define "mandate.settingsName" -}}
{{- printf "%s-settings" (include "mandate.fullname" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "mandate.mockUrl" -}}
{{- printf "http://%s-mock:8080" .Values.mock.oapRelease -}}
{{- end -}}

{{/* Surcharge de config/settings.yaml : bloc « settings » des values + valeurs imposées par le chart. */}}
{{- define "mandate.settings" -}}
{{- include "mandate.validate" . -}}
{{- $settings := deepCopy (default (dict) .Values.settings) -}}
{{- if eq .Values.mode "mock" -}}
{{- $vcfa := default (dict) $settings.vcfa -}}
{{- if not (hasKey $vcfa "org") }}{{ $_ := set $vcfa "org" "vcfa" }}{{ end -}}
{{- $_ := set $settings "vcfa" $vcfa -}}
{{- end -}}
{{- $storage := dict "data_dir" "" "config_file" "" "configmap_name" (include "mandate.configMapName" .) "configmap_key" .Values.configMap.key -}}
{{- if .Values.persistence.existingClaim }}{{ $_ := set $storage "data_dir" .Values.persistence.mountPath }}{{ end -}}
{{- if include "mandate.useConfigMap" . }}{{ $_ := set $storage "config_file" (printf "/etc/oap-mandate/%s" .Values.configMap.key) }}{{ end -}}
{{- $chart := dict "server" (dict "host" "0.0.0.0" "port" 3000) "storage" $storage -}}
{{- toYaml (mergeOverwrite $settings $chart) -}}
{{- end -}}

{{- define "mandate.validate" -}}
{{- if not (has .Values.mode (list "real" "mock")) -}}
{{- fail "mode doit valoir real ou mock" -}}
{{- end -}}
{{- if eq .Values.mode "mock" -}}
{{- $release := required "mock.oapRelease est obligatoire en mode mock" .Values.mock.oapRelease -}}
{{- if or (gt (len $release) 40) (not (regexMatch "^[a-z0-9]([-a-z0-9]*[a-z0-9])?$" $release)) -}}
{{- fail "mock.oapRelease doit être un nom de release OAP valide (40 caractères maximum)" -}}
{{- end -}}
{{- if hasKey .Values.mock "namespace" -}}
{{- fail "mock.namespace n'est plus accepté : Mandate utilise l'URL d'OAP et doit être installé dans le namespace d'OAP" -}}
{{- end -}}
{{- if .Values.vcfa.url -}}{{ fail "vcfa.url ne doit pas être défini en mode mock" }}{{- end -}}
{{- end -}}
{{- if and .Values.secret.adminUsername (not (or .Values.secret.adminPassword .Values.secret.adminPasswordHash)) -}}
{{- fail "secret.adminUsername est renseigné sans secret.adminPassword ni secret.adminPasswordHash" -}}
{{- end -}}
{{- if and .Values.ingress.enabled (not .Values.ingress.host) -}}
{{- fail "ingress.host est obligatoire quand ingress.enabled=true" -}}
{{- end -}}
{{- if not (kindIs "map" (default (dict) .Values.settings)) -}}
{{- fail "settings doit être un objet YAML (mêmes clés que config/settings.yaml)" -}}
{{- end -}}
{{- $moved := list -}}
{{- range $key := list "org" "verifyTls" "apiPath" "tokenPath" "connectTimeout" "readTimeout" "propertiesKey" -}}
{{- if hasKey $.Values.vcfa $key }}{{ $moved = append $moved (printf "vcfa.%s" $key) }}{{ end -}}
{{- end -}}
{{- range $key := list "session" "historyMax" "pollMinSeconds" "logLevel" "forwardedAllowIps" -}}
{{- if hasKey $.Values $key }}{{ $moved = append $moved $key }}{{ end -}}
{{- end -}}
{{- if $moved -}}
{{- fail (printf "Valeurs du chart 0.1 déplacées dans le bloc settings (clés de config/settings.yaml, voir docs/helm.md) : %s" (join ", " $moved)) -}}
{{- end -}}
{{- end -}}
