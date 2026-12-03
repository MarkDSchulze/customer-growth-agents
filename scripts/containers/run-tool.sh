#!/usr/bin/env sh
# Run a pinned infrastructure CLI from its official container image when it is not installed
# locally. Usage: run-tool.sh <image> <args...>. The repository is mounted at /workspace.
# Proxy and CA settings are forwarded only when present (e.g. behind an inspecting proxy).
set -eu
image="$1"; shift
set -- --rm --network host -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$(pwd):/workspace" -w /workspace "$image" "$@"
if [ -n "${https_proxy:-${HTTPS_PROXY:-}}" ]; then
  proxy="${https_proxy:-${HTTPS_PROXY:-}}"
  set -- -e "HTTPS_PROXY=$proxy" -e "https_proxy=$proxy" -e "NO_PROXY=${no_proxy:-${NO_PROXY:-}}" "$@"
fi
if [ -n "${TOOL_CA_BUNDLE:-}" ]; then
  set -- -v "$TOOL_CA_BUNDLE:/etc/ssl/certs/ca-certificates.crt:ro" -e SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt "$@"
fi
exec docker run "$@"
