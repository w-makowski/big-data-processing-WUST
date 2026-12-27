{{/* Nazwa bazowa wszystkich obiektów = nazwa wydania (np. "sentiment"). */}}
{{- define "sentiment.fullname" -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* Etykiety wspólne dla wszystkich obiektów. */}}
{{- define "sentiment.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{/* Etykiety, po których Service i Deployment wybierają pody usługi HTTP.
     "component: api" odróżnia je od podów Jobów, które mają te same name/instance. */}}
{{- define "sentiment.apiSelectorLabels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/component: api
{{- end -}}

{{/* Wspólne elementy kontenerów pipeline'u. */}}
{{- define "sentiment.pipelineImage" -}}
image: "{{ .Values.image.repository }}:{{ .Values.pipeline.image.tag }}"
imagePullPolicy: {{ .Values.image.pullPolicy }}
envFrom:
  - configMapRef:
      name: {{ include "sentiment.fullname" . }}-config
volumeMounts:
  - name: data
    mountPath: {{ .Values.config.dataDir }}
{{- end -}}

{{- define "sentiment.dataVolume" -}}
volumes:
  - name: data
    persistentVolumeClaim:
      claimName: {{ include "sentiment.fullname" . }}-data
{{- end -}}
