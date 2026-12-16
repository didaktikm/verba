#!/usr/bin/env bash
# Локальные проверки чарта: нужен только Helm 3, без кластера и реестра.
set -euo pipefail
chart="$(cd "$(dirname "$0")/../charts/verba" && pwd)"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export KUBECONFIG="$tmp/no-kubeconfig"
manifest="$tmp/rendered.yaml"
image="ghcr.io/didaktikm/verba/web@sha256:$(printf '%064d' 1)"
dev=(-f "$chart/values-dev.yaml")
prod=(-f "$chart/values-prod.yaml" --set-string "images.web=$image")

render() { helm template check "$chart" "$@" >"$manifest"; }
contains() { grep -Fq -- "$1" "$manifest" || { printf 'Missing: %s\n' "$1" >&2; exit 1; }; }
absent() { if grep -Fq -- "$1" "$manifest"; then printf 'Unexpected: %s\n' "$1" >&2; exit 1; fi; }
reject() { if render "$@" 2>/dev/null; then printf 'Expected rejection: %s\n' "$*" >&2; exit 1; fi; }

helm lint --strict "$chart"
helm lint --strict "$chart" "${dev[@]}"
helm lint --strict "$chart" "${prod[@]}"

render
contains 'image: "verba-web:local"'
contains 'readOnlyRootFilesystem: true'
contains 'runAsUser: 10001'
contains 'kind: PersistentVolumeClaim'
contains 'mountPath: /data'
contains 'value: "/data/verba.sqlite"'
contains 'value: "verbaadmin"'
contains 'name: FORWARDED_ALLOW_IPS'
contains 'value: "127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7"'
contains 'name: "verba-web"'
[[ $(grep -c 'path: /healthz$' "$manifest") == 3 ]] || { printf 'Expected three health probes\n' >&2; exit 1; }
absent 'kind: Ingress'
absent 'kind: Secret'

render --set cache.enabled=false
absent 'kind: PersistentVolumeClaim'
absent 'mountPath: /data'

render "${prod[@]}"
contains "image: \"$image\""
contains 'kind: Ingress'
contains 'host: "verba.fdecraft.ru"'
contains 'secretName: "verba-fdecraft-tls"'
contains 'name: "ghcr-pull"'
contains 'cert-manager.io/cluster-issuer: "letsencrypt-prod"'
contains 'kind: Middleware'
contains 'router.middlewares: "default-web-check-https-redirect@kubernetescrd"'
absent 'kind: Secret'
render "${prod[@]}" --set ingress.redirectHttps=false
absent 'kind: Middleware'

reject -f "$chart/values-prod.yaml"
reject -f "$chart/values-prod.yaml" --set-string images.web=verba:latest
reject --set ingress.enabled=true
reject --set-string llm.systemRole=admin
reject --set-string llm.baseUrl=not-a-url
reject --set-string 'imagePullSecrets[0]=Bad_Name'

printf 'Chart checks passed.\n'
