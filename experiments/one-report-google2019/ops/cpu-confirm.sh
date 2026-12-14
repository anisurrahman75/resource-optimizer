#!/usr/bin/env bash
# ops/cpu-confirm.sh: operator wrapper for the staged CPU confirmation (codex freeze-runbook items 2-4, review5 item 5
# review6 items 3-4 and review7 item 1, 2026-12-14). It adds what cpu_protocol.py cannot check itself (execution revision, pinned
# operator tools, placement, live limits and measured space) and calls the existing tools; it copies none of them.
#
#   cpu-confirm.sh pin-tools
#   cpu-confirm.sh fit b|c [--retry "INCIDENT: cause"]
#   cpu-confirm.sh open EVID [REVIEW]
#   cpu-confirm.sh prepare d|e|f|g|h CAMPAIGN_EVID
#   cpu-confirm.sh evaluate d|e|f|g|h CAMPAIGN_EVID [--retry "INCIDENT: cause"]
#   cpu-confirm.sh finalize CAMPAIGN_EVID
#
# pin-tools writes ops/cpu-confirm-tools.sha256, the digests of the untracked operator tools on this runner. Run it
# as the last step before the execution commit, from the runner worktree, and commit the file with it:
#     bash experiments/one-report-google2019/ops/cpu-confirm.sh pin-tools
#     git add experiments/one-report-google2019/ops/cpu-confirm-tools.sha256
# Every other command fails closed (exit 3, never retried automatically) unless HEAD is the frozen execution revision,
# no tracked file differs from HEAD, and the pinned tools match that file. Settings come from ops/cpu-confirm.env
# (tracked, so pinned by the revision).
#
# Evidence (validated by cpu_protocol.py itself, so a direct caller is bound the same way): EVID holds the one freeze
# packet research/evidence/<name>/; REVIEW (default: branch evidence/<name>) only adds <name>/review.json, recording
# decision GO for EVID, the execution revision and the freeze digest; CAMPAIGN_EVID descends from REVIEW and only
# adds campaign.json, campaign.json.sha256 and staged-digests.json (all three required; the files `open` leaves in
# .state/cpu-confirm/campaign-packet/, staged-digests.json being the local verify-staged summary at opening, whose
# freeze, campaign, fit and b-c part digests cpu_protocol.py checks) to the same packet. Use the same CAMPAIGN_EVID for prepare, evaluate and
# finalize of every cell; its committed campaign.json must be the live one, and its digest is the committed campaign
# digest every stage binds.
#   fit       host and placement checks, the cell's audit (ready --audit), then `cpu_protocol.py stage fit CELL`
#             under place_audit.py --watch.
#   open      b and c sealed and the fit reduced, then `cpu_protocol.py open-campaign --evidence-commit EVID
#             --review-commit REVIEW` writes results/staged/campaign.json once.
#   prepare   d-h order, the committed campaign and the cell's source identity (ready, without --audit) before
#             anything else, on both paths: no launcher, download or repair runs for unauthorized evidence. The frozen
#             union candidates and the pinned .state/inventory/CELL-parquet.tsv are copied to a private handoff and
#             checked against the freeze and the campaign; then download (phase-gate.sh admission, fetch_usage.sh under
#             --watch into a new raw log per attempt, "done instance_usage CELL" required), verify_provenance, audit
#             (place_audit.py with its own phased gates and watchdog), ready --audit, and removal of that attempt's
#             unused reader spool. Limits are rechecked between phases. A published audit is not redone: place_audit.py
#             is re-entered, which repairs a snapshot link or attempt record a crash left unpublished and revalidates.
#   evaluate  ready --audit, then `cpu_protocol.py stage evaluate CELL --campaign-evidence CAMPAIGN_EVID` under
#             --watch. A valid published part is complete even if the process failed afterwards.
#   finalize  all seven parts sealed, then `cpu_protocol.py finalize --campaign-evidence CAMPAIGN_EVID` under --watch.
#             Success only if `cpu_protocol.py verify-final --campaign-evidence CAMPAIGN_EVID` passes: the committed
#             campaign, the freeze and campaign digests, all seven part digests and every file hash of the final seal.
#             The same verifier decides whether an existing results/confirmation (a rerun, or a crash after
#             publication) is this campaign's complete result; anything else is refused.
#
# Exit 0: done or already complete. Exit 3: refused or failed; the log says whether a stage claim was made. A
# failure before a claim may be rerun once the cause is fixed, without --retry. A claimed attempt without a sealed
# part needs this log, the retained failed-attempt directory and a manual --retry "INCIDENT: cause". Exit 2: usage.
# Each invocation's output and exit status are kept in .state/cpu-confirm/logs/ (never overwritten).
set -uo pipefail

OPS=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
X=$(dirname "$OPS")
W=$(git -C "$X" rev-parse --show-toplevel) || { echo "cpu-confirm: not in a git work tree" >&2; exit 3; }
R=$X/results
S=$W/.state
D=$W/data/google-clusterdata-2019/v3
RUN=$S/cpu-confirm
SETTINGS=$OPS/cpu-confirm.env
TOOLS=$OPS/cpu-confirm-tools.sha256
PLACE=$S/audit-launch/place_audit.py
GATE=$S/event-reacquisition/phase-gate.sh
CHECK_LIMITS=$W/.agents/check-limits.sh
HOST_LIMITS=$W/.agents/hosts/$(hostname -s).env
PINNED=("$PLACE" "$GATE" "$CHECK_LIMITS" "$S/bin/duckdb" "$D/fetch_usage.sh" "$D/usage_provenance.py"
        "$D/verify_provenance" "$D/fetch.sh" "$D/droplist.sh")

usage() { sed -n '5,11p' "${BASH_SOURCE[0]}" >&2; exit 2; }
[ $# -ge 1 ] || usage

# One log per invocation: the outer process records the inner one's output and exit status.
if [[ ! -f ${CPU_CONFIRM_LOGGED:-} || ${CPU_CONFIRM_LOGGED:-} != "$RUN"/logs/* ]]; then
  mkdir -p "$RUN/logs" || { echo "cpu-confirm: cannot create $RUN/logs" >&2; exit 3; }
  log=$RUN/logs/$(date -u +%Y%m%dT%H%M%SZ)-$1${2:+-$2}-$$.log
  ( set -o noclobber; : > "$log" ) || { echo "cpu-confirm: log $log exists" >&2; exit 3; }
  { echo "# cpu-confirm.sh $*"; echo "# started $(date -u +%FT%TZ) on $(hostname -s) in $W"; } >> "$log"
  CPU_CONFIRM_LOGGED=$log bash "${BASH_SOURCE[0]}" "$@" 2>&1 | tee -a "$log"
  rc=${PIPESTATUS[0]}
  echo "# exit $rc at $(date -u +%FT%TZ)" >> "$log"
  echo "cpu-confirm: log $log (exit $rc)" >&2
  exit "$rc"
fi

note() { echo "$(date -u +%FT%TZ) $*"; }
refuse() { note "REFUSED: $*"; exit 3; }
jget() {   # FILE KEY...: a JSON value; strings bare, null or absent empty, anything else as JSON
  python3 -B -c 'import json,sys
v=json.load(open(sys.argv[1]))
for k in sys.argv[2:]:
    v=v.get(k) if isinstance(v,dict) else None
print("" if v is None else v if isinstance(v,str) else json.dumps(v,sort_keys=True))' "$@"
}
sha() { sha256sum "$1" | cut -c1-64; }
stamp() { date -u +%Y%m%dT%H%M%SZ; }

pin_list() { for p in "${PINNED[@]}"; do realpath -s --relative-to="$W" "$p"; done | LC_ALL=C sort; }

pin_tools() {
  local p tmp=$TOOLS.tmp.$$
  for p in "${PINNED[@]}"; do [ -f "$p" ] || refuse "pinned tool $p is missing"; done
  ( cd "$W" && pin_list | xargs -d '\n' sha256sum ) > "$tmp" && mv "$tmp" "$TOOLS" || { rm -f "$tmp"; refuse "cannot write $TOOLS"; }
  note "pinned $(wc -l < "$TOOLS") operator tools in $TOOLS; commit it with the execution revision"
}

check_tools() {
  [ -f "$TOOLS" ] || refuse "no $TOOLS: run 'cpu-confirm.sh pin-tools' and commit it with the execution revision"
  [ "$(cut -c67- "$TOOLS" | LC_ALL=C sort)" = "$(pin_list)" ] || refuse "$TOOLS does not list exactly the pinned tools"
  ( cd "$W" && sha256sum --quiet --strict -c "$TOOLS" ) || refuse "an operator tool differs from $TOOLS"
}

preflight() {   # revision, tracked tree, tools, settings, environment
  git -C "$W" diff --quiet HEAD -- || refuse "tracked files differ from HEAD: the runner must stay at the execution revision"
  EXEC=$(git -C "$W" rev-parse HEAD) || refuse "no HEAD"
  [ -f "$R/protocol-freeze.json" ] || refuse "no protocol freeze"
  local frozen; frozen=$(jget "$R/protocol-freeze.json" record chains cpu revision) || refuse "unreadable protocol freeze"
  [ "$EXEC" = "$frozen" ] || refuse "HEAD $EXEC is not the frozen execution revision $frozen"
  check_tools
  # shellcheck disable=SC1090
  source "$SETTINGS" || refuse "cannot read $SETTINGS"
  unset ONE_REPORT_BUNDLES ONE_REPORT_CHECKPOINT ONE_REPORT_CONFIRM_TOKEN ONE_REPORT_CONFIRM_LOCK_FD ONE_REPORT_HOST_LIMITS
  export ONE_REPORT_RESOURCE=cpu DUCKDB=$S/bin/duckdb AUDIT_WATCH_LOG=$RUN/watch.log PHASE_LOG=$RUN/phases.log
  FREEZE_SHA=$(jget "$R/protocol-freeze.json" sha256)
  note "execution revision $EXEC, freeze $FREEZE_SHA, wrapper $(sha "${BASH_SOURCE[0]}"), settings $(sha "$SETTINGS"), tools $(sha "$TOOLS")"
  cd "$X" || refuse "cannot enter $X"
  exec 9> "$RUN/wrapper.lock" && flock -n 9 || refuse "another cpu-confirm.sh is running"
}

limits() {   # live host limits, then a tightened copy for the admission gates (see cpu-confirm.env)
  "$CHECK_LIMITS" check || refuse "check-limits.sh check failed"
  LIMITS=$RUN/limits/$(stamp)-$$.env
  mkdir -p "$RUN/limits" || refuse "cannot create $RUN/limits"
  python3 -B - "$HOST_LIMITS" "$LIMITS" <<'PY' || refuse "cannot derive admission limits from $HOST_LIMITS"
import math, os, shutil, sys
found = {}
for line in open(sys.argv[1]):
    k, sep, v = line.split("#", 1)[0].strip().removeprefix("export ").partition("=")
    if sep:
        found[k.strip()] = v.strip().strip("'\"")
def number(name, source):
    value = float(source[name])
    if not (0 <= value < math.inf):
        raise SystemExit(f"{name}={source[name]!r} is not a finite non-negative number")
    return value
host = {k: number(k, found) for k in ("DATA_MIN_FREE_GB", "DATA_MAX_USED_GB", "ROOT_MAX_USED_PCT")}
stop = {k: number(k, os.environ) for k in ("AUDIT_DATA_STOP_FREE_GIB", "AUDIT_ROOT_STOP_PCT", "AUDIT_STOP_HEADROOM_GIB",
                                           "CONFIRM_ROOT_ADMIT_PCT")}
if stop["CONFIRM_ROOT_ADMIT_PCT"] >= stop["AUDIT_ROOT_STOP_PCT"]:
    raise SystemExit("CONFIRM_ROOT_ADMIT_PCT must be below AUDIT_ROOT_STOP_PCT")
root = shutil.disk_usage("/")
headroom_pct = 100 * stop["AUDIT_STOP_HEADROOM_GIB"] * 2**30 / (root.used + root.free)
derived = dict(DATA_PATH=found.get("DATA_PATH") or "/data",
               DATA_MIN_FREE_GB=max(host["DATA_MIN_FREE_GB"], stop["AUDIT_DATA_STOP_FREE_GIB"] + stop["AUDIT_STOP_HEADROOM_GIB"]),
               DATA_MAX_USED_GB=host["DATA_MAX_USED_GB"],
               ROOT_MAX_USED_PCT=round(min(host["ROOT_MAX_USED_PCT"], stop["CONFIRM_ROOT_ADMIT_PCT"],
                                           stop["AUDIT_ROOT_STOP_PCT"] - headroom_pct), 3))
text = lambda v: v if isinstance(v, str) else f"{v:g}"
with open(sys.argv[2] + ".tmp", "w") as f:
    f.write(f"# derived by ops/cpu-confirm.sh from {sys.argv[1]}: host limits tightened to the stops and admission ceiling\n")
    f.write("".join(f"{k}={text(v)}\n" for k, v in derived.items()))
os.replace(sys.argv[2] + ".tmp", sys.argv[2])
print("admission limits: " + ", ".join(f"{k}={text(v)}" for k, v in derived.items()))
PY
}

placement() { python3 -B "$PLACE" --check-placement || refuse "placement check failed"; }

commit_of() {   # a full commit id; cpu_protocol.py validates what the commit holds
  git -C "$W" rev-parse --verify --quiet "$1^{commit}" || refuse "$1 is not a commit"
}

logged_attempts() {   # CELL: stage-log entries for the cell
  python3 -B -c 'import json,sys,os
p=sys.argv[1]
print(sum(json.loads(l)["cell"]==sys.argv[2] for l in open(p)) if os.path.exists(p) else 0)' "$R/staged/stages.log" "$1"
}

staged_state() {   # [CAMPAIGN_EVID]: verify-staged JSON into $STATE (local verification without CAMPAIGN_EVID)
  STATE=$RUN/state-$$.json
  python3 -B cpu_protocol.py verify-staged ${1:+--campaign-evidence "$1"} > "$STATE.tmp" && mv "$STATE.tmp" "$STATE"
}

admission_env() {
  export ONE_REPORT_HOST_LIMITS=$LIMITS ONE_REPORT_DISK_MARGIN_GB=$CONFIRM_LOOP_MARGIN_GIB \
         ONE_REPORT_SCRATCH_COMPRESSION=$CONFIRM_SCRATCH_COMPRESSION
}

conclude() {   # KIND CELL RC BEFORE [CAMPAIGN_EVID]: a valid published part is complete whatever the exit status
  local kind=$1 cell=$2 rc=$3 before=$4 campaign=${5:-} after
  after=$(logged_attempts "$cell")
  if staged_state "$campaign" && [ -n "$(jget "$STATE" parts "$cell")" ]; then
    [ "$rc" = 0 ] || note "the stage exited $rc after publishing a valid part: the part is complete (cleanup failed)"
    note "sealed $kind $cell: complete.json $(jget "$STATE" parts "$cell"), receipt $(jget "$STATE" receipts "$cell"), stages.log $(jget "$STATE" stage_log_sha256)"
    exit 0
  fi
  if [ "$after" -gt "$before" ]; then
    note "FAILED after claim: attempt $after of $cell (exit $rc). Keep this log and results/staged/$cell/failed-$after (or attempt-$after, swept on the next start)."
    note "No automatic retry. A retry needs --retry \"INCIDENT: infrastructure cause\" with identical frozen inputs, campaign, fit and receipt."
  else
    note "REFUSED before any claim (exit $rc): fix the cause and rerun without --retry."
  fi
  exit 3
}

run_stage() {   # KIND CELL RETRY [CAMPAIGN_EVID]
  local kind=$1 cell=$2 retry=$3 campaign=${4:-} before rc
  limits
  placement
  before=$(logged_attempts "$cell")
  admission_env
  note "stage $kind $cell under place_audit.py --watch (attempts logged so far: $before)"
  python3 -B "$PLACE" --watch "$cell-$kind" -- python3 -B cpu_protocol.py stage "$kind" "$cell" \
    ${campaign:+--campaign-evidence "$campaign"} ${retry:+--retry "$retry"}
  rc=$?
  unset ONE_REPORT_HOST_LIMITS
  conclude "$kind" "$cell" "$rc" "$before" "$campaign"
}

already_sealed() {   # CELL [CAMPAIGN_EVID]: exit 0 if the cell's part is published and valid
  [ -e "$R/staged/$1/part" ] || return 0
  staged_state "${2:-}" || refuse "results/staged/$1/part exists but the staged records do not verify"
  [ -n "$(jget "$STATE" parts "$1")" ] || refuse "results/staged/$1/part exists but is not a sealed part"
  note "$1 is already sealed: complete.json $(jget "$STATE" parts "$1"), receipt $(jget "$STATE" receipts "$1")"
  exit 0
}

retry_arg() {   # parse an optional --retry REASON
  RETRY=
  if [ $# -gt 0 ]; then
    [ "$1" = --retry ] && [ $# = 2 ] && [ -n "${2// }" ] || usage
    RETRY=$2
  fi
}

cmd_fit() {
  local cell=$1; shift
  [[ $cell =~ ^[bc]$ ]] || usage
  retry_arg "$@"
  preflight
  already_sealed "$cell"
  limits
  placement
  python3 -B cpu_protocol.py ready "$cell" --audit || refuse "$cell is not ready for its fit stage"
  run_stage fit "$cell" "$RETRY"
}

cmd_open() {
  [ $# -ge 1 ] && [ $# -le 2 ] || usage
  preflight
  local evid rev packet out=$RUN/campaign-packet
  evid=$(commit_of "$1")
  packet=$(git -C "$W" ls-tree -r --name-only "$evid" -- research/evidence | grep -E '^research/evidence/[^/]+/protocol-freeze\.json$') \
    && [ "$(printf '%s\n' "$packet" | wc -l)" = 1 ] || refuse "$evid must hold exactly one freeze packet"
  packet=$(dirname "$packet")
  rev=$(commit_of "${2:-evidence/${packet##*/}}")
  if [ -e "$R/staged/campaign.json" ]; then
    [ "$(jget "$R/staged/campaign.json" evidence_commit)" = "$evid" ] && [ "$(jget "$R/staged/campaign.json" review_commit)" = "$rev" ] \
      || refuse "a campaign already exists for another evidence or review commit"
    staged_state || refuse "the existing campaign does not verify"
    note "the campaign is already open: $(jget "$STATE" campaign_sha256)"
  else
    staged_state || refuse "the staged records do not verify"
    [ -n "$(jget "$STATE" parts b)" ] && [ -n "$(jget "$STATE" parts c)" ] && [ -n "$(jget "$STATE" fit_sha256)" ] \
      || refuse "seal b and c and reduce the fit before opening"
    limits
    python3 -B cpu_protocol.py open-campaign --evidence-commit "$evid" --review-commit "$rev" \
      || refuse "open-campaign refused the evidence ($evid) or review ($rev)"
    staged_state || refuse "the new campaign does not verify"
  fi
  rm -rf "$out.tmp" && mkdir -p "$out.tmp" && cp "$R/staged/campaign.json" "$out.tmp/" \
    && (cd "$out.tmp" && sha256sum campaign.json > campaign.json.sha256) && cp "$STATE" "$out.tmp/staged-digests.json" \
    && rm -rf "$out" && mv "$out.tmp" "$out" || refuse "cannot write $out"
  note "campaign $(jget "$STATE" campaign_sha256) (review $rev). Add $out/{campaign.json,campaign.json.sha256,staged-digests.json} to $packet/ in a commit on top of $rev that changes nothing else; that commit is CAMPAIGN_EVID."
}

audit_and_check() {   # CELL CAMPAIGN_EVID: run or re-enter place_audit.py, then the audit against the campaign
  local rc
  limits
  placement
  AUDIT_RECORD=$S/audit-launch/$1.attempt.json python3 -B "$PLACE" "$1" "$S/usage-$1.log"
  rc=$?
  [ "$rc" = 0 ] || refuse "the audit of $1 did not pass or could not be revalidated (place_audit.py exit $rc)"
  python3 -B cpu_protocol.py ready "$1" --campaign-evidence "$2" --audit || refuse "the audit of $1 does not match the campaign"
  note "audit of $1: passed.json $(sha "$R/cpu/extraction-audit-$1/passed.json")"
}

drop_reader() {   # CELL: that attempt's unused reader spool (confirmation builds a fresh spool); after ready --audit
  local cell=$1 record=$S/audit-launch/$1.attempt.json r size mount attempt
  [ -f "$record" ] || return 0
  # place_audit.py --reader: the reader recorded for the attempt that published this audit generation
  r=$(AUDIT_RECORD=$record python3 -B "$PLACE" --reader "$cell") || refuse "cannot validate the reader of $cell"
  [ -n "$r" ] && [ -e "$r" ] || return 0
  attempt=$(dirname "$r")
  [ "$(basename "$r")" = reader ] && [[ $(basename "$attempt") =~ ^attempt-[0-9]+$ ]] \
    && [ "$(dirname "$attempt")" = "$AUDIT_LOOP/$cell" ] || refuse "$r is not an attempt reader under $AUDIT_LOOP/$cell"
  [ -d "$r" ] && [ ! -L "$r" ] || refuse "$r is not a real directory"
  [ "$(realpath -e -- "$r")" = "$r" ] || refuse "$r has a symlinked ancestor"
  mount=$(findmnt -n -o TARGET -T "$r") && [ "$mount" = "$CONFIRM_READER_MOUNT" ] \
    || refuse "$r is on ${mount:-no mount}, not the mounted loop $CONFIRM_READER_MOUNT"
  size=$(du -sb -- "$r" | cut -f1) || refuse "cannot measure $r"
  echo "$(date -u +%FT%TZ) $size $r cpu-confirm: unused audit reader of $cell (staged confirmation builds a fresh spool)" \
    >> "$S/deletions.log" || refuse "cannot write .state/deletions.log; $r kept"
  rm -rf -- "$r" || refuse "cannot remove $r (logged in .state/deletions.log)"
  note "removed the reader $r ($size bytes; logged in .state/deletions.log)"
}

cmd_prepare() {
  [ $# = 2 ] || usage
  local cell=$1 ce h=$RUN/handoff/$1 need count frozen_cands pinned_inv inv=$S/inventory/$1-parquet.tsv attempt rc
  [[ $cell =~ ^[d-h]$ ]] || usage
  preflight
  ce=$(commit_of "$2")
  # Authorization first, on both paths: the committed campaign, d-h order and the cell's source identity.
  python3 -B cpu_protocol.py ready "$cell" --campaign-evidence "$ce" || refuse "$cell is not ready for preparation"
  if [ -f "$R/cpu/extraction-audit-$cell/passed.json" ]; then
    # Published: re-enter the launcher, which repairs a snapshot link or record a crash left behind and revalidates.
    note "the audit of $cell is published: re-entering place_audit.py to revalidate it"
    audit_and_check "$cell" "$ce"
    drop_reader "$cell"
    note "$cell is prepared"
    exit 0
  fi
  frozen_cands=$(jget "$R/protocol-freeze.json" record chains cpu evidence_sha256 "funnel-local/$cell/candidates.parquet")
  [ -n "$frozen_cands" ] || refuse "the freeze binds no union candidates for $cell"
  pinned_inv=$(jget "$R/staged/campaign.json" sources "$cell" source_inventory)
  [ -n "$pinned_inv" ] || refuse "the campaign pins no source listing for $cell"
  rm -rf "$h" && mkdir -p -m 700 "$h" || refuse "cannot create the handoff $h"
  cp "$R/funnel-local/$cell/candidates.parquet" "$h/candidates.parquet" && cp "$inv" "$h/inventory.tsv" || refuse "cannot copy the handoff"
  handoff_ok() {
    [ "$(sha "$h/candidates.parquet")" = "$frozen_cands" ] || refuse "the union candidates of $cell differ from the freeze"
    [ "$(sha "$h/inventory.tsv")" = "$pinned_inv" ] || refuse "$inv differs from the campaign's source listing of $cell"
    [ ! -e "$D/processed/$cell/source-inventory.tsv" ] || cmp -s "$h/inventory.tsv" "$D/processed/$cell/source-inventory.tsv" \
      || refuse "processed/$cell/source-inventory.tsv differs from the pinned listing"
  }
  handoff_ok
  count=$("$DUCKDB" -noheader -list -c "SELECT count(*) FROM read_parquet('$h/candidates.parquet')") || refuse "cannot count the candidates"
  [[ $count =~ ^[0-9]+$ ]] || refuse "candidate count '$count'"
  need=$(python3 -c 'import math,sys;print(math.ceil(int(sys.argv[1])*float(sys.argv[2])/1024))' "$count" "$CONFIRM_USAGE_MIB_PER_CANDIDATE")
  # 1. download: admission (live limits, projected growth less what is on disk), then the fetch under the live stops
  limits
  placement
  PHASE_HOST_LIMITS=$LIMITS "$GATE" "$cell-usage" "$need" "$CONFIRM_NEED_ROOT_GIB" \
    "$D/processed/$cell/instance_usage" "$D/processed/$cell/usage_population" || refuse "the download gate refused ($count candidates, $need GiB)"
  attempt=$S/usage-$cell.attempt-$(stamp)-$$.log         # one raw log per attempt, never truncated
  ( set -o noclobber; : > "$attempt" ) || refuse "cannot create $attempt"
  note "usage download of $cell: raw log $attempt"
  python3 -B "$PLACE" --watch "$cell-usage" -- bash -c '"$1" "$2" "$3" "$4" >> "$5" 2>&1' _ \
    "$D/fetch_usage.sh" "$cell" "$h/candidates.parquet" "$h/inventory.tsv" "$attempt"
  rc=$?
  cat "$attempt" >> "$S/usage-$cell.log" || refuse "cannot append $attempt to usage-$cell.log"
  tail -3 "$attempt"
  [ "$rc" = 0 ] && [ "$(tail -n 1 "$attempt")" = "done instance_usage $cell" ] || refuse "the usage download of $cell did not complete (exit $rc)"
  handoff_ok
  # 2. provenance, then the audit (place_audit.py's start gate is the measured audit budget; its watchdog the stops)
  "$D/verify_provenance" "$cell" "$h/candidates.parquet" "$h/inventory.tsv" || refuse "verify_provenance $cell failed"
  audit_and_check "$cell" "$ce"
  drop_reader "$cell"
  note "$cell is prepared"
}

cmd_evaluate() {
  [ $# -ge 2 ] || usage
  local cell=$1 ce; ce=$2; shift 2
  [[ $cell =~ ^[d-h]$ ]] || usage
  retry_arg "$@"
  preflight
  ce=$(commit_of "$ce")
  already_sealed "$cell" "$ce"
  limits
  placement
  python3 -B cpu_protocol.py ready "$cell" --campaign-evidence "$ce" --audit || refuse "$cell is not ready for evaluation"
  run_stage evaluate "$cell" "$RETRY" "$ce"
}

verified_final() {   # CAMPAIGN_EVID: the one check of a published result, existing or just finalized
  local seal
  seal=$(python3 -B cpu_protocol.py verify-final --campaign-evidence "$1") && [[ $seal =~ ^[0-9a-f]{64}$ ]] || return 1
  note "verified results/confirmation: confirmation.json $seal, campaign evidence $1"
}

cmd_finalize() {
  [ $# = 1 ] || usage
  preflight
  local ce c rc; ce=$(commit_of "$1")
  if [ -e "$R/confirmation" ] || [ -L "$R/confirmation" ]; then
    verified_final "$ce" || refuse "results/confirmation exists but is not a complete final result for campaign evidence $ce"
    note "already finalized"
    exit 0
  fi
  staged_state "$ce" || refuse "the staged records or the committed campaign do not verify"
  for c in b c d e f g h; do [ -n "$(jget "$STATE" parts "$c")" ] || refuse "$c has no sealed part"; done
  limits
  placement
  admission_env
  python3 -B "$PLACE" --watch finalize -- python3 -B cpu_protocol.py finalize --campaign-evidence "$ce"
  rc=$?
  verified_final "$ce" || refuse "finalize (exit $rc) left no result that verifies for campaign evidence $ce"
  [ "$rc" = 0 ] || note "finalize exited $rc after publishing a result that verifies: the result is complete"
  note "finalized"
}

command=$1; shift
case $command in
  pin-tools) [ $# = 0 ] || usage; pin_tools ;;
  fit) [ $# -ge 1 ] || usage; cmd_fit "$@" ;;
  open) cmd_open "$@" ;;
  prepare) cmd_prepare "$@" ;;
  evaluate) cmd_evaluate "$@" ;;
  finalize) cmd_finalize "$@" ;;
  *) usage ;;
esac
