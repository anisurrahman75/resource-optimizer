#!/bin/bash
# Check this machine against its limits in .agents/hosts/<hostname -s>.env.
#   check-limits.sh [check]  print the figures; exit 0 if within limits, 3 if not (or no limits file)
#   check-limits.sh show     print the figures and always exit 0
#   check-limits.sh hook     Claude Code PreToolUse hook: reads the tool call as JSON on stdin and blocks
#                            (exit 2) a Bash command that starts work while the machine is over a limit.
#                            Commands containing LIMITS_OVERRIDE=1 pass and are logged; use that only for
#                            commands that free disk or memory.
set -u
DIR=$(cd "$(dirname "$0")" && pwd)
HOST=$(hostname -s)
CONF=$DIR/hosts/$HOST.env
MODE=${1:-check}

measure() {
  if [ ! -r "$CONF" ]; then
    REPORT="no limits file for host '$HOST': create $CONF from .agents/hosts/example.env"
    return 3
  fi
  # shellcheck disable=SC1090
  source "$CONF"
  local fail=0 data_free data_used root_pct mem_avail slice_room
  data_free=$(df -BG --output=avail "$DATA_PATH" | tail -1 | tr -dc 0-9)
  data_used=$(df -BG --output=used "$DATA_PATH" | tail -1 | tr -dc 0-9)
  root_pct=$(df --output=pcent / | tail -1 | tr -dc 0-9)
  mem_avail=$(awk '/^MemAvailable:/ {printf "%d", $2/1048576}' /proc/meminfo)
  # room left under our own cgroup ceiling (user.slice MemoryMax), which is what OOM-kills our jobs;
  # working set = usage minus inactive file cache (the kernel can drop that cache), as kubelet measures it
  local cg=/sys/fs/cgroup/user.slice ws=0
  [ -r $cg/memory.current ] && ws=$(( $(cat $cg/memory.current) - $(awk '$1=="inactive_file" {print $2}' $cg/memory.stat) ))
  slice_room=$(( SLICE_MEMORY_MAX_GB - ws / 1073741824 ))
  REPORT="host $HOST ($HOST_CORES cores, ${HOST_RAM_GB}G RAM, our memory ceiling ${SLICE_MEMORY_MAX_GB}G)"
  line() {  # name value op limit unit
    local ok=1
    case $3 in
      ge) [ "$2" -ge "$4" ] || ok=0 ;;
      le) [ "$2" -le "$4" ] || ok=0 ;;
    esac
    if [ $ok = 1 ]; then REPORT+=$'\n'"  ok    $1: $2$5 (limit $([ $3 = ge ] && echo '>=' || echo '<=') $4$5)"
    else REPORT+=$'\n'"  OVER  $1: $2$5 (limit $([ $3 = ge ] && echo '>=' || echo '<=') $4$5)"; fail=1; fi
  }
  line "$DATA_PATH free" "$data_free" ge "$DATA_MIN_FREE_GB" G
  line "$DATA_PATH used" "$data_used" le "$DATA_MAX_USED_GB" G
  line "/ used" "$root_pct" le "$ROOT_MAX_USED_PCT" %
  line "memory available" "$mem_avail" ge "$MEM_MIN_AVAILABLE_GB" G
  line "room under our ${SLICE_MEMORY_MAX_GB}G ceiling" "$slice_room" ge "$MEM_MIN_AVAILABLE_GB" G
  [ $fail = 0 ] || return 3
}

case $MODE in
  check) measure; rc=$?; echo "$REPORT"; exit $rc ;;
  show)  measure; echo "$REPORT"; exit 0 ;;
  hook)
    input=$(cat)
    [ "$(jq -r '.tool_name // empty' <<<"$input")" = Bash ] || exit 0
    cmd=$(jq -r '.tool_input.command // empty' <<<"$input")
    # Commands that start or grow work. Inspection and cleanup (df, du, ls, rm, mv, systemctl stop, git)
    # always pass, so an agent can still free space when a limit is breached.
    heavy='systemctl[[:space:]]+--user[[:space:]]+(start|restart|enable)|run-job\.sh|(^|[^[:alnum:]_.-])(python3?|duckdb|rsync|cp|make|docker|wget|gsutil|gcloud|bq)([[:space:]]|$)|go[[:space:]]+(build|test|run)|git[[:space:]]+clone|curl[^|]*[[:space:]](-o|-O|--output)'
    grep -Eq "$heavy" <<<"$cmd" || exit 0
    if grep -q 'LIMITS_OVERRIDE=1' <<<"$cmd"; then
      echo "$(date -u +%FT%TZ) override: $cmd" >> "$DIR/../.state/limits-override.log" 2>/dev/null
      exit 0
    fi
    measure && exit 0
    { echo "Blocked by .agents/check-limits.sh: this machine is over a safety limit, so do not start work."
      echo "$REPORT"
      echo "Free disk or memory first (see .agents/machine.md), or ask the user."; } >&2
    exit 2 ;;
  *) echo "usage: $0 [check|show|hook]" >&2; exit 64 ;;
esac
