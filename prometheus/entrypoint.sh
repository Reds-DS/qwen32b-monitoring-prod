#!/bin/sh
# Fill the vLLM target in from VLLM_URL, because Prometheus does not expand env vars.
set -eu
case "$VLLM_URL" in
  https://*) scheme=https ;;
  http://*)  scheme=http ;;
  *) echo "VLLM_URL in .env must start with http:// or https:// (got: '$VLLM_URL')" >&2; exit 1 ;;
esac
host=${VLLM_URL#*://}
host=${host%%/*}
sed -e "s|__SCHEME__|$scheme|" -e "s|__HOST__|$host|" \
  /etc/prometheus/prometheus.yml > /tmp/prometheus.yml
exec prometheus --config.file=/tmp/prometheus.yml \
  --storage.tsdb.path=/prometheus --storage.tsdb.retention.time=15d
