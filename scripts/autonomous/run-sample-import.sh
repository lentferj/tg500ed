#!/usr/bin/env bash
# Drive the sample-import waves until done or a wave exhausts the ladder.
# Safe to restart: completed waves have a marker in the log directory.
set -uo pipefail
root="$(git rev-parse --show-toplevel)"
cd "$root" || exit 2
logdir="${SAMPLE_IMPORT_LOG_DIR:-/tmp/opencode/sample-import}"
mkdir -p "$logdir/done" "$logdir/failed" "$logdir/reports" "$logdir/logs"
touch "$logdir/started"

waves=(W1 W2 W3 W4 W5 W6)
if [ "${SAMPLE_IMPORT_HARDWARE:-0}" = "1" ]; then
  waves+=(W7)
fi
for wave in "${waves[@]}"; do
  if [ -f "$logdir/done/$wave" ]; then
    echo "run-sample-import: $wave already done"
    continue
  fi
  echo "run-sample-import: starting $wave"
  if ! scripts/autonomous/run-wave.sh "$wave"; then
    echo "run-sample-import: $wave failed; stopping" >&2
    exit 1
  fi
done
echo "run-sample-import: all waves done"
touch "$logdir/finished"
