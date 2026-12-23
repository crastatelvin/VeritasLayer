{{- define "veritaslayer.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "veritaslayer.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name (include "veritaslayer.name" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "veritaslayer.labels" -}}
app.kubernetes.io/name: {{ include "veritaslayer.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "veritaslayer.secretName" -}}
{{- if .Values.secrets.existingSecret -}}
{{- .Values.secrets.existingSecret -}}
{{- else -}}
{{- include "veritaslayer.fullname" . -}}
{{- end -}}
{{- end -}}

{{- define "veritaslayer.env" -}}
- name: VERITAS_ENV
  value: {{ .Values.config.env | quote }}
- name: VERITAS_DB_ROLE
  value: {{ .Values.config.dbRole | quote }}
- name: VERITAS_CORS_ORIGINS
  value: {{ .Values.config.corsOrigins | quote }}
- name: VERITAS_PUBLIC_URL
  value: {{ .Values.config.publicUrl | quote }}
- name: VERITAS_DATA_DIR
  value: {{ .Values.config.dataDir | quote }}
- name: VERITAS_ALLOW_LOCAL_KEYS
  value: {{ .Values.config.allowLocalKeys | quote }}
- name: VERITAS_METRICS_TOKEN
  value: {{ .Values.config.metricsToken | quote }}
- name: VERITAS_DATABASE_URL
  valueFrom:
    secretKeyRef:
      name: {{ include "veritaslayer.secretName" . }}
      key: database-url
- name: VERITAS_SESSION_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ include "veritaslayer.secretName" . }}
      key: session-secret
- name: VERITAS_API_KEY_PEPPER
  valueFrom:
    secretKeyRef:
      name: {{ include "veritaslayer.secretName" . }}
      key: api-key-pepper
{{- end -}}
