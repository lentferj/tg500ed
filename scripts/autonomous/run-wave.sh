#!/usr/bin/env bash
# Run one sample-import wave through the free-model ladder.
# Usage: scripts/autonomous/run-wave.sh W1
set -uo pipefail

wave="${1:?usage: run-wave.sh W1}"
root="$(git rev-parse --show-toplevel)"
cd "$root" || exit 2
branch="$(git branch --show-current)"
if [ "$branch" != "sample-import" ]; then
  echo "run-wave: refusing to run on branch '$branch' (want sample-import)" >&2
  exit 2
fi

logdir="${SAMPLE_IMPORT_LOG_DIR:-/tmp/opencode/sample-import}"
mkdir -p "$logdir/logs" "$logdir/done" "$logdir/reports"
if [ -f "$logdir/done/$wave" ]; then
  echo "run-wave: $wave already done"
  exit 0
fi

ladder=(
  "opencode/deepseek-v4.1-flash-free"
  "opencode/flint-40b-free"
  "opencode-go/iceman-contributor-free"
  "opencode-go/subq-savant-1.4-free"
  "opencode-go/muse-spark-1.3-contributor"
  "opencode-go/beam-contributor"
  "opencode-go/deepseek-v4.1-flash"
)

prompt=$(cat <<PROMPT
You are the wave orchestrator for the tg500ed autonomous sample-import run.

Wave: $wave
Repository: $root
Branch: sample-import (do not switch, merge or push)

Read docs/SAMPLE-IMPORT-WAVES.md and docs/SAMPLE-IMPORT-PLAN.md first. Complete
only the tasks under "$wave" in the wave document. Delegate every atomic task
to the \`atomic-worker\` subagent; do not implement code yourself. Use small
tasks and the free-model ladder. Try each task at most three times per model,
then move down the ladder. Run the focused tests named by the task. Do not
commit; the shell runner commits only after the full gate passes.

This is an unattended run. Do not ask questions. Do not touch hardware or MIDI
unless the wave explicitly says to and SAMPLE_IMPORT_HARDWARE=1. Do not edit
files outside the wave's scope. Write your report to
$logdir/reports/$wave-report.md and return a concise summary.
PROMPT
)

for model in "${ladder[@]}"; do
  for attempt in 1 2 3; do
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    log="$logdir/logs/${wave}-${stamp}-$(echo "$model" | tr '/:' '__')-${attempt}.log"
    echo "run-wave: $wave model=$model attempt=$attempt log=$log"
    timeout --signal=TERM 7200 \
      opencode run --agent wave-orchestrator --model "$model" --auto --archived \
        --format json --title "sample-import $wave $model #$attempt" \
        "$prompt" >"$log" 2>&1
    status=$?
    if [ "$status" -eq 0 ]; then
      echo "run-wave: $wave gate"
      if make check >"$logdir/logs/${wave}-gate-${stamp}.log" 2>&1; then
        if git diff --quiet && git diff --cached --quiet; then
          echo "run-wave: $wave made no changes" | tee -a "$log"
        else
          git add -A
          git commit -m "sample-import: $wave ($model)" >/dev/null
        fi
        touch "$logdir/done/$wave"
        echo "run-wave: $wave done"
        exit 0
      else
        echo "run-wave: $wave full gate failed; see $logdir/logs/${wave}-gate-${stamp}.log" >&2
      fi
    else
      echo "run-wave: $wave model=$model attempt=$attempt failed (status $status)" >&2
    fi
    sleep 5
  done
done

echo "run-wave: $wave exhausted the ladder" >&2
touch "$logdir/failed/$wave" 2>/dev/null || true
exit 1
