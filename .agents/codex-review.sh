#!/bin/bash
# codex-review.sh NAME: read-only Codex review. Reads the request .state/codex/NAME.md and writes Codex's answer to
# .state/codex/NAME.out. While the account is over its usage limit it retries every 15 minutes; it never switches
# accounts. Model and effort come from .agents/codex.env. Safe to repeat. Run long reviews as a research@ job:
# jobs/codex-NAME.env with STEPS=('$S/codex/ask.sh NAME').
set -u
A=$(cd "$(dirname "$0")" && pwd); ROOT=$(cd "$A/.." && pwd); C=$ROOT/.state/codex
[ $# = 1 ] || { echo "usage: $0 NAME" >&2; exit 64; }
[ -r "$C/$1.md" ] || { echo "no review request at $C/$1.md" >&2; exit 3; }
source "$A/codex.env" || exit 3
CODEX=${CODEX_BIN:-$(command -v codex || echo "$HOME/.local/bin/codex")}
while :; do
  "$CODEX" exec -m "$CODEX_MODEL" -c model_reasoning_effort="\"$CODEX_EFFORT\"" -c sandbox_mode='"read-only"' \
    --cd "$ROOT" - < "$C/$1.md" > "$C/$1.out.tmp" 2>&1
  rc=$?
  if grep -q "hit your usage limit" "$C/$1.out.tmp"; then
    echo "$(date -u +%T) usage limit; retrying in 15 min"; sleep 900; continue
  fi
  mv "$C/$1.out.tmp" "$C/$1.out"; exit $rc
done
