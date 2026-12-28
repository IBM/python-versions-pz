#!/usr/bin/env bash
# Retry only when the failed command reports a transient connection error.
set -euo pipefail
log=$(mktemp)
trap 'rm -f "$log"' EXIT
for attempt in 1 2 3; do
    if "$@" 2>&1 | tee "$log"; then
        exit 0
    else
        status=$?
    fi
    if (( attempt == 3 )) || ! grep -Eiq 'All attempts to connect to .* failed|connection (reset|timed out|aborted)|temporary failure in name resolution|read timed out|could not resolve host' "$log"; then
        exit "$status"
    fi
    sleep "$((attempt * 10))"
done
