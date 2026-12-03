#!/usr/bin/env sh
# Start a local Docker daemon when the CLI is installed but no daemon is running
# (for example in an ephemeral cloud container). No-op when Docker already responds.
set -eu
if docker info >/dev/null 2>&1; then echo "Docker daemon already running."; exit 0; fi
command -v dockerd >/dev/null 2>&1 || { echo "dockerd is not installed." >&2; exit 1; }
log="${DOCKERD_LOG:-${TMPDIR:-/tmp}/dockerd.log}"
nohup dockerd >"$log" 2>&1 &
for _ in $(seq 1 30); do
  if docker info >/dev/null 2>&1; then echo "Docker daemon started (log: $log)."; exit 0; fi
  sleep 1
done
echo "Docker daemon did not start; see $log" >&2
exit 1
