"""CPU-scope protocol freeze and confirmation (research/design/amendment-autopilot-primary.md).

Memory is deferred, so the confirmatory sequence is CPU only and protocol.py (protected) cannot freeze or confirm
it: its freeze and confirmation iterate every resource profile. This module reuses protocol.py's CPU freeze chain
and writes the same canonical record path, results/protocol-freeze.json, with an explicit schema and scope, so
only one freeze of either kind can exist. The record also binds the amendment, the locked E-class table, the
amended evaluator and a dated development record; the maintainer supplies the amendment digest they approved.

precision writes results/cpu/pilot-a-primary: the planning projection of the confirmatory contrast (CPU E-class vs
shared Autopilot-style, amended harms, matured cohort) from the pilot ledger and the d-h planning counts. The freeze
and both verifiers recompute and bind it; the pilot's own precision.md is the legacy grid E vs P report.

    python3 -B cpu_protocol.py precision
    python3 -B cpu_protocol.py freeze --approved-amendment-sha256 HEX --development-record PATH
    python3 -B cpu_protocol.py verify
    python3 -B cpu_protocol.py confirm [--retry REASON]     (single-pass freezes only; the CLI freeze is staged)
    python3 -B cpu_protocol.py stage fit b|c [--retry REASON]
    python3 -B cpu_protocol.py reduce-fit
    python3 -B cpu_protocol.py open-campaign --evidence-commit EVID --review-commit REVIEW
    python3 -B cpu_protocol.py stage evaluate d..h --campaign-evidence CAMPAIGN_EVID [--retry REASON]
    python3 -B cpu_protocol.py ready CELL [--campaign-evidence CAMPAIGN_EVID] [--audit]
    python3 -B cpu_protocol.py verify-staged [--campaign-evidence CAMPAIGN_EVID]
    python3 -B cpu_protocol.py finalize --campaign-evidence CAMPAIGN_EVID
    python3 -B cpu_protocol.py verify-final --campaign-evidence CAMPAIGN_EVID

The freeze also binds the d-h source identities (each cell's public source listing and downloader rows); the
campaign must carry the same map. The staged stages are normally run through ops/cpu-confirm.sh (fit, open,
prepare, evaluate, finalize), which adds the revision, review, placement and live-space checks.

confirm replays b-h once (b-c fit, d-h evaluated) and publishes results/confirmation with the amended evaluator's
decision record over cells d-h. A claim file is created before any outcome is opened; a second attempt needs
--retry with a reason, which is appended to the claim log.
"""
import argparse
from contextlib import contextmanager
from datetime import date, datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

import amended_eval
import protocol
from protocol import ASSIGNMENT, RESULTS, checksum, digest, read, snapshot_dir, source_manifest_prefix
from resources import PROFILE, PROFILES
from sql.duckdb.run import EXPERIMENT, ROOT
import stats
from stats import writejson

SCHEMA = "cpu-scope/1"
FREEZE = RESULTS/"protocol-freeze.json"
CONFIRMATION = RESULTS/"confirmation"
CLAIM = RESULTS/"confirmation.claim"
LOCK = RESULTS/"confirmation.lock"
TOKEN = "ONE_REPORT_CONFIRM_TOKEN"   # single use: run.py --phase confirm scores only under the live claim's token
LOCK_FD = "ONE_REPORT_CONFIRM_LOCK_FD"  # the claim lock's descriptor, inherited so the scorer keeps the lock alive
SCORED_CELLS = "bcdefgh"
AMENDMENT = amended_eval.AMENDMENT
DECISION_CELLS = tuple(ASSIGNMENT["confirmation"])
DRAWS = 10000
PILOT = RESULTS/"cpu"/"pilot-a"
PRIMARY_PRECISION = RESULTS/"cpu"/"pilot-a-primary"
PRECISION_FILES = ("dispersion.json", "precision.md")


def relative(path):
    return str(Path(path).resolve().relative_to(ROOT))


def cpu_chain():
    """protocol.py's freeze chain for CPU, computed in a fresh process like protocol.freeze_inputs."""
    out = subprocess.check_output([sys.executable, "-B", protocol.__file__, "_chain"],
                                  env=dict(os.environ, ONE_REPORT_RESOURCE="cpu"), text=True)
    chain = json.loads(out)
    if chain["resource"] != "cpu":
        raise ValueError("freeze chain resource differs")
    return chain


def rule():
    """The confirmatory rule in words and numbers; every value is also fixed by the hashed code."""
    import run
    cpu = PROFILES["cpu"]
    return dict(method=amended_eval.METHOD["cpu"], frozen_table_sha256=run.FROZEN_SHA256,
                sequence=[dict(contrast=f"{r}/{amended_eval.METHOD[r]}-{c}", min_reduction=str(m),
                               status="not_applicable" if r == "memory" or needs else "tested")
                          for r, c, m, needs in amended_eval.SEQUENCE],
                issue_week=amended_eval.ISSUE_WEEK, decision_cells=list(DECISION_CELLS), draws=DRAWS,
                seed=stats.SEED, harm_limits=list(cpu.harm_limits),
                deferred=["memory (scope change, 2026-12-05)", "per-instance Autopilot (shared rule)"])


def primary_precision():
    """The confirmatory contrast's dispersion and projection, from the bound pilot ledger and planning funnels."""
    import precision
    ledger = PILOT/"ledger.ndjson"
    if read(PILOT/"pilot-input.json")["outputs"]["ledger.ndjson"] != digest(ledger):
        raise ValueError("pilot ledger differs from its binding; repeat pilot")
    pilot = json.loads(json.dumps(precision.primary_dispersion(ledger), default=float))
    return pilot, precision.primary_projection(pilot, precision.planned_sizes(protocol.planning_funnels(), "cpu"))


def write_precision():
    """Publish results/cpu/pilot-a-primary once, atomically."""
    if PROFILE.name != "cpu":
        raise ValueError("the primary precision report runs with ONE_REPORT_RESOURCE=cpu")
    if PRIMARY_PRECISION.exists():
        raise FileExistsError(PRIMARY_PRECISION)
    pilot, text = primary_precision()
    with TemporaryDirectory(dir=RESULTS, prefix=".precision-") as tmp:
        out = Path(tmp)/"precision"
        out.mkdir()
        writejson(out/"dispersion.json", pilot)
        (out/"precision.md").write_text(text)
        out.rename(PRIMARY_PRECISION)
    return PRIMARY_PRECISION


def precision_binding():
    """Recompute the primary precision report; it must equal the published files, which the freeze binds."""
    if not all((PRIMARY_PRECISION/name).is_file() for name in PRECISION_FILES):
        raise ValueError("no primary precision report; run cpu_protocol.py precision")
    pilot, text = primary_precision()
    if read(PRIMARY_PRECISION/"dispersion.json") != pilot:
        raise ValueError("primary precision dispersion differs from the pilot ledger")
    if (PRIMARY_PRECISION/"precision.md").read_text() != text:
        raise ValueError("primary precision table differs from its dispersion and planning counts")
    return dict(contrast=pilot["contrast"], pilot_ledger_sha256=digest(PILOT/"ledger.ndjson"),
                files={relative(PRIMARY_PRECISION/n): digest(PRIMARY_PRECISION/n) for n in PRECISION_FILES})


def dated(text):
    """True if the text holds at least one valid calendar date (YYYY-MM-DD, also inside an ISO timestamp)."""
    for match in re.finditer(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)", text):
        try:
            date.fromisoformat(match.group(1))
            return True
        except ValueError:
            pass
    return False


def freeze_inputs(development_record):
    import run
    files = {relative(p): digest(p) for p in (AMENDMENT, run.FROZEN, EXPERIMENT/"amended_eval.py")}
    if files[relative(run.FROZEN)] != run.FROZEN_SHA256:
        raise ValueError("frozen E-class table differs from run.FROZEN_SHA256")
    dev = Path(development_record)
    if not dated(dev.read_text(encoding="utf-8")):
        raise ValueError("the development record must be a dated log (YYYY-MM-DD entries)")
    return dict(schema=SCHEMA, scope="cpu", chains=dict(cpu=cpu_chain()), assignment=ASSIGNMENT,
                files=files, rule=rule(), development_record=dict(path=relative(dev), sha256=digest(dev)),
                precision=precision_binding(), source_identity=source_identities())


MODES = ("staged", "single-pass")


def freeze(approved_amendment, development_record, mode="staged"):
    """The CLI writes the staged format only (codex review6 item 3: the single pass would bypass the reviewed
    campaign). mode="single-pass" exists for the fixture that checks staged results equal the single pass."""
    if mode not in MODES:
        raise ValueError(f"unknown confirmation mode {mode!r}")
    if FREEZE.exists():
        raise FileExistsError(FREEZE)
    if PROFILE.name != "cpu":
        raise ValueError("the CPU-scope freeze runs with ONE_REPORT_RESOURCE=cpu")
    record = freeze_inputs(development_record)
    if approved_amendment != record["files"][relative(AMENDMENT)]:
        raise ValueError("supply the maintainer-approved amendment SHA-256")
    record.update(approved_amendment_sha256=approved_amendment, downloader_manifest=source_manifest_prefix(),
                  confirmation_mode=mode,
                  frozen_utc=datetime.now(timezone.utc).isoformat(),
                  dirty=bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=EXPERIMENT)))
    # Durable and atomic: the record is fsynced before its exclusive link, the directory entry after it. The link
    # never replaces an existing freeze of either kind.
    publish_json(FREEZE, dict(record=record, sha256=checksum(record)))
    return FREEZE


def verify_cpu(envelope):
    record = envelope["record"]
    if checksum(record) != envelope["sha256"]:
        raise ValueError("protocol freeze record hash differs")
    if record.get("schema") != SCHEMA or record.get("scope") != "cpu":
        raise ValueError("not a CPU-scope freeze")
    if PROFILE.name != "cpu":
        raise ValueError(f"CPU-scope freeze cannot confirm {PROFILE.name}")
    if record["approved_amendment_sha256"] != digest(AMENDMENT):
        raise ValueError("approved amendment differs")
    manifest = record["downloader_manifest"]
    if source_manifest_prefix(manifest["bytes"]) != manifest:
        raise ValueError("frozen downloader manifest prefix changed")
    current = freeze_inputs(ROOT/record["development_record"]["path"])
    for key, value in current.items():
        if record.get(key) != value:
            raise ValueError(f"protocol freeze mismatch: {key}")
    return envelope["sha256"]


def verify_freeze():
    """Dispatch on the stored record: (digest, scope). Unknown schemas are rejected."""
    if not FREEZE.is_file():
        raise ValueError("confirmation requires a protocol freeze")
    envelope = read(FREEZE)
    schema = envelope.get("record", {}).get("schema")
    if schema is None:
        return protocol.verify_freeze(), "cpu+memory"
    if schema == SCHEMA:
        return verify_cpu(envelope), "cpu"
    raise ValueError(f"unknown protocol freeze schema {schema!r}")


def audit_digests():
    """The b-h CPU audit receipts the confirmation replays; each pins its snapshot's file hashes."""
    return {c: digest(protocol.audit_dir(c, "cpu")/"passed.json") for c in SCORED_CELLS}


def claims():
    return [json.loads(x) for x in CLAIM.read_text().splitlines()] if CLAIM.exists() else []


def token_digest(token):
    return sha256(token.encode()).hexdigest()


def attempt_dir(attempt):
    return RESULTS/f".confirm-attempt-{attempt}"


@contextmanager
def exclusive():
    """Held from the claim through publication, and by the scorer that inherits it, so no two overlap."""
    with LOCK.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("a confirmation is in progress") from None
        yield f


def write_claims(entries, first):
    """Replace the claim log atomically and durably; the first claim never replaces an existing one."""
    with TemporaryDirectory(dir=RESULTS) as tmp:
        staged = Path(tmp)/"claim"
        with staged.open("w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in entries))
            f.flush()
            os.fsync(f.fileno())
        if first:
            os.link(staged, CLAIM)  # FileExistsError: outcomes were already opened once
        else:
            os.replace(staged, CLAIM)
    fsync_dir(RESULTS)  # the claim's directory entry is durable before any scoring starts


def preserve(work, attempt, error):
    """Keep a failed or abandoned attempt as evidence: hash its files, then move it out of the way."""
    if not (work/"attempt.json").exists():
        writejson(work/"attempt.json", dict(attempt=attempt, error=error,
                  files=protocol.hashes(work, [p for p in work.rglob("*") if p.is_file()])))
    work.rename(RESULTS/f"confirmation-failed-{attempt}")


def opened_attempts():
    """Attempts whose scorer verified its inputs and went on to open outcomes."""
    return sorted(int(d.name.rsplit("-", 1)[1]) for d in RESULTS.glob("confirmation-failed-*")
                  if (d/"opened").exists())


def claim(freeze_digest, retry, token):
    """Record an opening of d-h outcomes before any is scored. Call with the claim lock held."""
    if retry is not None and not retry.strip():
        raise ValueError("--retry needs a reason")
    earlier = claims()
    if retry is None and (earlier or CLAIM.exists()):
        raise FileExistsError(CLAIM)
    if retry is not None and not earlier:
        raise ValueError("--retry needs an earlier, unpublished claim")
    # Validate every receipt against its snapshot first, so a faulty receipt cannot bind the claim.
    for cell in SCORED_CELLS:
        protocol.audited(cell)
    inputs = audit_digests()
    if any(e.get("freeze_sha256") != freeze_digest for e in earlier):
        raise ValueError("retry differs from the first claim: the freeze changed")
    # Corrected receipts may replace earlier ones only while no attempt has opened outcomes.
    rebound = bool(earlier) and inputs != earlier[-1]["inputs"]
    if rebound and opened_attempts():
        raise ValueError("retry differs from the claim: b-h audit receipts changed after outcomes were opened")
    attempt = len(earlier) + 1
    entry = dict(utc=datetime.now(timezone.utc).isoformat(), attempt=attempt, freeze_sha256=freeze_digest,
                 retry=retry, inputs=inputs, rebound_inputs=rebound, token_sha256=token_digest(token))
    write_claims(earlier + [entry], first=retry is None)
    return attempt


def check_claim():
    """Called by run.py --phase confirm under a CPU-scope freeze: only the live, locked claim may score, once."""
    token, entries = os.environ.get(TOKEN), claims()
    if (not token or not entries or entries[-1].get("token_sha256") != token_digest(token)
            or CONFIRMATION.exists()):
        raise ValueError("CPU-scope confirmation scores only through cpu_protocol.py confirm")
    refused = "CPU-scope confirmation scores only while holding the inherited claim lock"
    try:
        fd = int(os.environ[LOCK_FD])
        held = os.fstat(fd)
    except (KeyError, ValueError, OSError):
        raise ValueError(refused) from None
    if (held.st_dev, held.st_ino) != (os.stat(LOCK).st_dev, os.stat(LOCK).st_ino):
        raise ValueError(refused)
    try:
        # Succeeds only if this descriptor's open file description holds the lock (or nobody does);
        # an independently opened descriptor is refused while another process holds it.
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError(refused) from None
    # Forked workers close their copy, so orphaned pool workers cannot keep the lock after the scorer dies.
    os.register_at_fork(after_in_child=lambda: os.close(fd))
    if entries[-1]["inputs"] != audit_digests():
        raise ValueError("b-h audit receipts changed after the claim")
    try:
        with (attempt_dir(entries[-1]["attempt"])/"scorer").open("x") as f:  # the token is single use
            f.write(f"{os.getpid()}\n")
    except FileExistsError:
        raise ValueError("this claim's token was already used") from None
    except FileNotFoundError:
        raise ValueError("the claimed attempt directory is missing") from None


def fsync_dir(path):
    directory = os.open(path, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def mark_opened():
    """run.py calls this after verifying its inputs and before scoring: from here outcomes are open.

    The receipts must still be the claimed ones, so a correction made during loading fails this attempt before
    any outcome is opened (and a retry may rebind it). The marker is durable before scoring starts."""
    entry = claims()[-1]
    if entry["inputs"] != audit_digests():
        raise ValueError("b-h audit receipts changed during the attempt; nothing was scored")
    work = attempt_dir(entry["attempt"])
    with (work/"opened").open("x") as f:
        f.write(datetime.now(timezone.utc).isoformat() + "\n")
        f.flush()
        os.fsync(f.fileno())
    fsync_dir(work)


def confirm(retry=None):
    freeze_digest, scope = verify_freeze()
    if scope != "cpu":
        raise ValueError("use protocol.py confirm for a two-resource freeze")
    if read(FREEZE)["record"].get("confirmation_mode") != "single-pass":
        raise ValueError("this freeze is confirmed in staged mode only (ops/cpu-confirm.sh); the single pass is disabled")
    if CONFIRMATION.exists():
        raise FileExistsError(CONFIRMATION)
    with exclusive() as lock:
        if CONFIRMATION.exists():
            raise FileExistsError(CONFIRMATION)
        if STAGED.exists():  # checked under the lock: stage() creates it only while holding the lock
            raise ValueError("a staged confirmation exists; the single pass is excluded")
        for left in sorted(RESULTS.glob(".confirm-attempt-*")):  # killed before its handler ran
            preserve(left, int(left.name.rsplit("-", 1)[1]), "abandoned: the confirming process ended abruptly")
        token = secrets.token_hex(32)
        attempt = claim(freeze_digest, retry, token)
        # Not a temporary directory: a failed attempt keeps its journals as evidence. Owner-only.
        work = attempt_dir(attempt)
        work.mkdir(mode=0o700)
        fsync_dir(RESULTS)
        out = work/"confirmation"
        target = out/"cpu"
        env = {k: v for k, v in os.environ.items() if k not in ("ONE_REPORT_CHECKPOINT", TOKEN, LOCK_FD)}
        env["ONE_REPORT_RESOURCE"] = "cpu"
        try:
            paths = [snapshot_dir(c, "cpu") for c in SCORED_CELLS]
            subprocess.run([sys.executable, "-B", EXPERIMENT/"run.py", "--phase", "confirm",
                            "--local-extraction", *map(str, paths), "--out", target], check=True,
                           env=dict(env, **{TOKEN: token, LOCK_FD: str(lock.fileno())}), pass_fds=(lock.fileno(),))
            if read(target/"protocol.json") != dict(freeze_sha256=freeze_digest, scope="cpu"):
                raise ValueError("confirmation results have a different freeze")
            # Relative ledger path, so the decision record stays valid after publication.
            subprocess.run([sys.executable, "-B", EXPERIMENT/"amended_eval.py", "--cpu", "cpu/ledger.ndjson",
                            "--cells", ",".join(DECISION_CELLS), "--draws", str(DRAWS), "--out", "decisions.json"],
                           check=True, cwd=out, env=env)
            decisions = read(out/"decisions.json")
            if decisions["cells"] != sorted(DECISION_CELLS):
                raise ValueError("decision record covers different cells")
            if verify_freeze() != (freeze_digest, "cpu") or claims()[-1]["inputs"] != audit_digests():
                raise ValueError("freeze or inputs changed during confirmation")
            for cell in SCORED_CELLS:  # rehash every snapshot: the replayed files must still be the audited ones
                protocol.audited(cell)
            files = [p for p in out.rglob("*") if p.is_file()]
            writejson(out/"confirmation.json", dict(scope="cpu", freeze_sha256=freeze_digest, attempt=attempt,
                      primary=decisions["primary"],
                      sequence=[(c["contrast"], c["status"]) for c in decisions["contrasts"]],
                      files=protocol.hashes(out, files)))
        except BaseException as error:
            preserve(work, attempt, repr(error))
            raise
        out.rename(CONFIRMATION)
        for marker in ("scorer", "opened"):
            (work/marker).unlink()
        work.rmdir()
    return CONFIRMATION

# ---------------------------------------------------------------------------------------------------------------
# Staged confirmation: one cell's data at a time (a cell needs most of the 300 GB budget while it is audited and
# replayed). Fit b, fit c, reduce the fit, open the campaign once, evaluate d..h one cell at a time, finalize.
# Every stage runs under the claim lock with a single-use token; the evaluation of a cell rehashes its snapshot
# after use and seals its part before the snapshot may be evicted. The decisions equal the single pass
# (test_staged.py; test_protocol.py cpu_scope), except summary.json's input_sha256, which in staged mode is the
# SHA-256 of the ordered per-cell row digests.
# 2026-12-14 (codex freeze-runbook item 4, review5 item 5): the launcher (before its claim), the child scorer, ready,
# verify-staged and finalize share validate_campaign / admit_evaluation / check_part: the committed campaign digest,
# the freeze and its source identities, the canonical fit, the sealed b-c parts and receipts, each part's kind,
# freeze and attempt against the stage log, each evaluation part's fit, and d->h order from the sealed prior parts.

STAGED = RESULTS/"staged"
STAGE_LOG = STAGED/"stages.log"
FIT = STAGED/"fit.json"
CAMPAIGN = STAGED/"campaign.json"
FIT_CELLS, EVAL_CELLS = "bc", "defgh"
CHAIN_KEYS = {"resource", "grid", "design_sha256", "register", "cohort", "plan_sha256", "assignment",
              "extraction_sql", "analysis_sha256", "evidence_sha256", "input_manifest_sha256",
              "confirmation_format", "revision"}


def light_chain(chain):
    """protocol.freeze_chain without its cell-a snapshot rehash and d-h planning inventory checks (both ran in
    full when the freeze was made): everything else is recomputed and must equal the frozen chain."""
    if set(chain) != CHAIN_KEYS:
        raise ValueError("unexpected freeze chain fields; update the staged verifier")
    if protocol.bundle_path("a"):
        raise ValueError("staged confirmation runs on live audits, not bundles")
    plan = protocol.PLAN.read_text()
    pilot_dir = RESULTS/"cpu"/"pilot-a"
    binding = read(pilot_dir/"pilot-input.json")
    if binding["sources"] != protocol.pilot_sources() or binding["outputs"] != protocol.pilot_outputs(pilot_dir):
        raise ValueError("pilot inputs or outputs changed; repeat pilot")
    if protocol.dispersion(pilot_dir/"ledger.ndjson") != read(pilot_dir/"dispersion.json"):
        raise ValueError("pilot dispersion differs from ledger")
    scripts = [q for q in EXPERIMENT.glob("*.py") if not q.name.startswith("test_")]
    scripts.extend((EXPERIMENT/"sql").rglob("*.py"))
    audit = protocol.audit_dir("a", "cpu")
    import csv
    with (audit/"input-manifest.tsv").open() as f:
        if list(csv.reader(f, delimiter="\t")) != protocol.manifest_rows("a"):
            raise ValueError("cell a's downloader rows differ from its audited input manifest")
    evidence = {}
    for key in chain["evidence_sha256"]:
        evidence[key] = digest(protocol.planning_funnels()/key.split("/", 1)[1] if key.startswith("funnel-local/")
                               else RESULTS/key)
    current = dict(resource="cpu", grid=[list(g) for g in PROFILES["cpu"].grid],
                   design_sha256=digest(protocol.PLAN.with_name("memory-extension.md")),
                   register=plan.split("## 2. Protocol register\n", 1)[1].split("\n## 3.", 1)[0].strip(),
                   cohort=plan.split("## 3. Google extraction and audit gate\n", 1)[1].split("\n## 4.", 1)[0].strip(),
                   plan_sha256=digest(protocol.PLAN), assignment=ASSIGNMENT,
                   extraction_sql={str(q.relative_to(EXPERIMENT)): q.read_text() for q in (EXPERIMENT/"sql").rglob("*.sql")},
                   analysis_sha256=protocol.hashes(EXPERIMENT, scripts), evidence_sha256=evidence,
                   input_manifest_sha256=digest(audit/"input-manifest.tsv"), confirmation_format="audited-local",
                   revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=EXPERIMENT, text=True).strip())
    for key in CHAIN_KEYS:
        if json.loads(json.dumps(current[key])) != chain[key]:
            raise ValueError(f"protocol freeze mismatch: chain {key}")


def verify_staged():
    """The CPU-scope freeze, verified without cell a's snapshot. Returns its digest."""
    if not FREEZE.is_file():
        raise ValueError("confirmation requires a protocol freeze")
    envelope = read(FREEZE)
    record = envelope["record"]
    if checksum(record) != envelope["sha256"]:
        raise ValueError("protocol freeze record hash differs")
    if record.get("schema") != SCHEMA or record.get("scope") != "cpu" or PROFILE.name != "cpu":
        raise ValueError("staged confirmation needs a CPU-scope freeze and ONE_REPORT_RESOURCE=cpu")
    if record.get("confirmation_mode") != "staged":
        raise ValueError("this freeze is not in the staged mode")
    if record["approved_amendment_sha256"] != digest(AMENDMENT):
        raise ValueError("approved amendment differs")
    manifest = record["downloader_manifest"]
    if source_manifest_prefix(manifest["bytes"]) != manifest:
        raise ValueError("frozen downloader manifest prefix changed")
    light_chain(record["chains"]["cpu"])
    dev = ROOT/record["development_record"]["path"]
    import run
    files = {relative(q): digest(q) for q in (AMENDMENT, run.FROZEN, EXPERIMENT/"amended_eval.py")}
    current = dict(schema=SCHEMA, scope="cpu", assignment=ASSIGNMENT, files=files, rule=rule(),
                   development_record=dict(path=relative(dev), sha256=digest(dev)), precision=precision_binding())
    for key, value in current.items():
        if record.get(key) != value:
            raise ValueError(f"protocol freeze mismatch: {key}")
    # The d-h source identities were recomputed by the full verifier when the freeze was made; the light verifier
    # does not need d-h listings live (a sealed cell's data may be rotated), so it checks their shape only. They are
    # compared with the live listings when the campaign opens and when each cell is prepared and evaluated.
    identities = record.get("source_identity")
    if (not isinstance(identities, dict) or set(identities) != set(EVAL_CELLS)
            or any(not isinstance(v, dict) or set(v) != {"source_inventory", "input_manifest"} for v in identities.values())):
        raise ValueError("protocol freeze mismatch: source_identity")
    return envelope["sha256"]


def stage_log():
    return [json.loads(x) for x in STAGE_LOG.read_text().splitlines()] if STAGE_LOG.exists() else []


def write_log(path, entries):
    """Replace an append-only log atomically and durably."""
    with TemporaryDirectory(dir=path.parent) as tmp:
        staged_file = Path(tmp)/"log"
        with staged_file.open("w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in entries))
            f.flush()
            os.fsync(f.fileno())
        os.replace(staged_file, path)
    fsync_dir(path.parent)


def publish_json(path, value):
    """Write a JSON record once, atomically and durably."""
    with TemporaryDirectory(dir=path.parent) as tmp:
        staged_file = Path(tmp)/"record"
        writejson(staged_file, value)
        with staged_file.open("rb+") as f:
            os.fsync(f.fileno())
        os.link(staged_file, path)  # FileExistsError: never replaced
    fsync_dir(path.parent)


def receipt(cell):
    return digest(protocol.audit_dir(cell, "cpu")/"passed.json")


def source_identity(cell):
    """The cell's independent source listing (the public bucket's shard list with md5s and sizes, which
    verify_provenance checks every usage shard against) and its input manifest rows, in the audit's TSV layout."""
    import csv
    import io
    rows = io.StringIO()
    csv.writer(rows, delimiter="\t", lineterminator="\n").writerows(protocol.manifest_rows(cell))
    listing = protocol.DATA/"processed"/cell/"source-inventory.tsv"
    if not listing.exists():
        raise ValueError(f"no source listing for {cell}: regenerate its funnel before opening the campaign")
    data = listing.read_bytes()  # validate and hash the same bytes
    tables = {r[1] for r in csv.reader(io.StringIO(data.decode()), delimiter="\t") if len(r) == 5
              and r[0] == cell and r[2].endswith(".parquet.gz")}
    missing = {"collection_events", "instance_events", "instance_usage"} - tables
    if missing:  # the campaign seals this listing once: it must already be the full public listing
        raise ValueError(f"source listing for {cell} lacks {', '.join(sorted(missing))} shards")
    return dict(source_inventory=sha256(data).hexdigest(), input_manifest=sha256(rows.getvalue().encode()).hexdigest())


def source_identities():
    """The d-h source identities bound at freeze: each cell's public listing and downloader rows."""
    return {c: source_identity(c) for c in EVAL_CELLS}


def check_sources(cell):
    """An evaluation cell must use the sources pinned when the campaign opened, and its audit must have read them."""
    pinned = read(CAMPAIGN)["sources"][cell]
    if source_identity(cell) != pinned:
        raise ValueError(f"{cell} source listing or input manifest differs from the campaign's")
    if digest(protocol.audit_dir(cell, "cpu")/"input-manifest.tsv") != pinned["input_manifest"]:
        raise ValueError(f"{cell} audit read a different input manifest than the campaign pinned")


def part_dir(cell):
    return STAGED/cell/"part"


def sealed_part(cell):
    """A completed part: its completion record and every file hash must still hold."""
    part = part_dir(cell)
    record = read(part/"complete.json")
    files = [q for q in part.rglob("*") if q.is_file() and q.name != "complete.json"]
    if record["cell"] != cell or record["files"] != protocol.hashes(part, files):
        raise ValueError(f"staged part for {cell} differs from its completion record")
    return record


# Git evidence (codex review6 items 3-4). The freeze packet research/evidence/<name>/ is committed in a descendant of
# the execution revision (EVID); the review is a later commit that only adds <packet>/review.json (REVIEW); the
# campaign evidence commit (CAMPAIGN_EVID) descends from REVIEW and only adds campaign.json, its checksum and the
# staged digest summary (staged-digests.json, all three required) to the same packet, so every reviewed file stays
# byte-for-byte. Opening needs EVID and REVIEW; every evaluation, ready, verify-staged --campaign-evidence, finalize
# and verify-final need CAMPAIGN_EVID, whose committed campaign.json must be the live one: its digest is the committed
# campaign digest, and the committed staged-digests.json must hold the campaign's opening digests (opening_digests).
COMMIT = re.compile(r"[0-9a-f]{40}")
EVIDENCE = "research/evidence"
FREEZE_PACKET = {"protocol-freeze.json", "execution-revision.txt", "freeze-record.sha256", "protocol-freeze.json.sha256"}
CAMPAIGN_PACKET = ("campaign.json", "campaign.json.sha256", "staged-digests.json")
REVIEW_FIELDS = ("reviewer", "source", "utc")


def git(*args):
    result = subprocess.run(["git", *args], cwd=EXPERIMENT, capture_output=True)
    if result.returncode:
        raise ValueError(f"git {' '.join(args)}: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout


def full_commit(value, what):
    """A full commit id naming an existing commit (no refs or abbreviations: the records keep exact ids)."""
    if not isinstance(value, str) or not COMMIT.fullmatch(value):
        raise ValueError(f"the {what} must be a full lower-case commit id")
    if git("rev-parse", "--verify", f"{value}^{{commit}}").decode().strip() != value:
        raise ValueError(f"the {what} {value} is not a commit")
    return value


def descends(ancestor, commit):
    return subprocess.run(["git", "merge-base", "--is-ancestor", ancestor, commit], cwd=EXPERIMENT,
                          capture_output=True).returncode == 0


def changes(old, new):
    """[(status, path)] between two commits, renames as delete + add."""
    lines = git("diff", "--name-status", "--no-renames", "-z", old, new).decode().split("\0")
    return [(lines[i], lines[i + 1]) for i in range(0, len(lines) - 1, 2)]


def freeze_evidence(evidence_commit, review_commit):
    """Validate the committed freeze packet and its review against the live freeze. Returns the packet path."""
    full_commit(evidence_commit, "evidence commit")
    full_commit(review_commit, "review commit")
    envelope = read(FREEZE)
    revision = envelope["record"]["chains"]["cpu"]["revision"]
    if evidence_commit == revision or not descends(revision, evidence_commit):
        raise ValueError("the evidence commit must be a descendant of the execution revision")
    found = [n for n in git("ls-tree", "-r", "--name-only", "-z", evidence_commit, "--", EVIDENCE).decode().split("\0")
             if re.fullmatch(rf"{EVIDENCE}/[^/]+/protocol-freeze\.json", n)]
    if len(found) != 1:
        raise ValueError("the evidence commit must hold exactly one freeze packet")
    packet = found[0].rsplit("/", 1)[0]
    shown = {n: git("show", f"{evidence_commit}:{packet}/{n}") for n in sorted(FREEZE_PACKET)}
    if (shown["protocol-freeze.json"] != FREEZE.read_bytes()
            or shown["execution-revision.txt"].decode().strip() != revision
            or shown["freeze-record.sha256"].decode().strip() != envelope["sha256"]
            or shown["protocol-freeze.json.sha256"].decode() != f"{digest(FREEZE)}  protocol-freeze.json\n"):
        raise ValueError(f"the committed freeze packet {packet} differs from the live freeze")
    if review_commit == evidence_commit or not descends(evidence_commit, review_commit):
        raise ValueError("the review commit must be a descendant of the evidence commit")
    if changes(evidence_commit, review_commit) != [("A", f"{packet}/review.json")]:
        raise ValueError(f"the review commit must only add {packet}/review.json")
    review = json.loads(git("show", f"{review_commit}:{packet}/review.json"))
    expected = dict(evidence_commit=evidence_commit, execution_revision=revision, freeze_sha256=envelope["sha256"],
                    decision="GO")
    if any(review.get(k) != v for k, v in expected.items()) or not all(
            isinstance(review.get(k), str) and review[k].strip() for k in REVIEW_FIELDS):
        raise ValueError("review.json does not approve this evidence commit, execution revision and freeze")
    return packet


def campaign_evidence(campaign_commit):
    """Validate the committed campaign against the live one and its reviewed freeze packet; returns its digest."""
    if not CAMPAIGN.is_file():
        raise ValueError("open the campaign before evaluating d-h")
    campaign = read(CAMPAIGN)
    packet = freeze_evidence(campaign.get("evidence_commit"), campaign.get("review_commit"))
    review = campaign["review_commit"]
    full_commit(campaign_commit, "campaign evidence commit")
    if campaign_commit == review or not descends(review, campaign_commit):
        raise ValueError("the campaign evidence commit must be a descendant of the review commit")
    added = changes(review, campaign_commit)
    if sorted(added) != sorted(("A", f"{packet}/{n}") for n in CAMPAIGN_PACKET):
        raise ValueError(f"the campaign evidence commit must only add {', '.join(CAMPAIGN_PACKET)} to {packet}")
    committed = git("show", f"{campaign_commit}:{packet}/campaign.json")
    if committed != CAMPAIGN.read_bytes():
        raise ValueError("the live campaign.json differs from the committed campaign")
    found = sha256(committed).hexdigest()
    if git("show", f"{campaign_commit}:{packet}/campaign.json.sha256").decode() != f"{found}  campaign.json\n":
        raise ValueError("the committed campaign checksum differs")
    try:
        summary = json.loads(git("show", f"{campaign_commit}:{packet}/staged-digests.json"))
    except json.JSONDecodeError:
        summary = None
    opening_digests(summary, campaign, found)
    return found


OPENING_DIGESTS = {"verification", "freeze_sha256", "revision", "parts", "receipts", "fit_sha256", "campaign_sha256",
                   "stage_log_sha256", "evidence_commit", "review_commit"}


def opening_log_digest():
    """The stage log as it stood when the campaign opened: every line before the first d-h entry (no fit stage runs
    once the fit is reduced, and no evaluation before the campaign opens). None without a log."""
    if not STAGE_LOG.exists():
        return None
    prefix = []
    for line in STAGE_LOG.read_bytes().splitlines(keepends=True):
        if json.loads(line)["cell"] in EVAL_CELLS:
            break
        prefix.append(line)
    return sha256(b"".join(prefix)).hexdigest()


def opening_digests(summary, campaign, campaign_sha256):
    """staged-digests.json: the local verify-staged summary taken when the campaign opened (ops/cpu-confirm.sh open).
    Its freeze, campaign, fit and b-c part digests and receipts must be the campaign's, with no evaluation part, and
    its stage-log digest that of the log's opening prefix (opening_log_digest)."""
    envelope = read(FREEZE)
    expected = dict(verification="local", freeze_sha256=envelope["sha256"],
                    revision=envelope["record"]["chains"]["cpu"]["revision"], parts=campaign["development_parts"],
                    receipts=campaign["development_receipts"], fit_sha256=campaign["fit_sha256"],
                    campaign_sha256=campaign_sha256, evidence_commit=campaign["evidence_commit"],
                    review_commit=campaign["review_commit"])
    expected["stage_log_sha256"] = opening_log_digest()
    if not isinstance(summary, dict) or set(summary) != OPENING_DIGESTS:
        raise ValueError("the committed staged-digests.json has an unexpected layout")
    wrong = sorted(k for k, v in expected.items() if summary[k] != v)
    if wrong:
        raise ValueError(f"the committed staged-digests.json differs from the opened campaign: {', '.join(wrong)}")


STAGE_KIND = {**{c: "fit-cell" for c in FIT_CELLS}, **{c: "evaluate-cell" for c in EVAL_CELLS}}
CAMPAIGN_KEYS = {"utc", "freeze_sha256", "fit_sha256", "development_parts", "development_receipts",
                 "evaluation_cells", "planned_sources", "sources", "evidence_commit", "review_commit"}


def check_part(cell, freeze_digest, fit_sha256=None, campaign_sha256=None):
    """A sealed part checked against the stage log: its kind, freeze, attempt and receipt must be those of the cell's
    last logged attempt, and an evaluation part must have used the campaign's fit (codex freeze-runbook item 4)."""
    record = sealed_part(cell)
    kind = STAGE_KIND[cell]
    meta = read(part_dir(cell)/"part.json")
    if (record.get("stage"), record.get("freeze_sha256")) != (kind, freeze_digest) or (
            meta.get("stage"), meta.get("cell"), meta.get("freeze_sha256")) != (kind, cell, freeze_digest):
        raise ValueError(f"staged part for {cell} is of another kind or freeze")
    mine = [e for e in stage_log() if e["cell"] == cell]
    last = mine[-1] if mine else {}
    if (last.get("attempt"), last.get("stage"), last.get("freeze_sha256"), last.get("receipt")) != (
            record.get("attempt"), kind, freeze_digest, record.get("receipt")):
        raise ValueError(f"staged part for {cell} is not its last logged attempt")
    if kind == "evaluate-cell":
        if fit_sha256 is None or meta.get("fit_sha256") != fit_sha256 or last.get("fit_sha256") != fit_sha256:
            raise ValueError(f"the evaluation part for {cell} used a different fit")
        if campaign_sha256 is not None and last.get("campaign_sha256") != campaign_sha256:
            raise ValueError(f"the evaluation part for {cell} ran under a different campaign")
    return record


def validate_campaign(freeze_digest, committed=None):
    """The campaign as the stage launcher, the child scorer, `ready`, `verify-staged` and finalize check it: the
    committed digest (when given), the verified freeze, its source identities, the canonical fit, and the sealed b-c
    parts and receipts it opened with; every evaluation logged so far ran under this campaign. Returns
    (campaign, digest)."""
    if not CAMPAIGN.is_file():
        raise ValueError("open the campaign before evaluating d-h")
    found = digest(CAMPAIGN)
    if committed is not None and found != committed:
        raise ValueError("campaign.json differs from the committed campaign digest")
    campaign = read(CAMPAIGN)
    record = read(FREEZE)["record"]
    if set(campaign) != CAMPAIGN_KEYS or campaign["evaluation_cells"] != list(EVAL_CELLS):
        raise ValueError("campaign.json has an unexpected layout")
    if campaign["freeze_sha256"] != freeze_digest:
        raise ValueError("campaign differs from the freeze")
    if campaign["sources"] != record["source_identity"]:
        raise ValueError("campaign source identities differ from the freeze's")
    if campaign["planned_sources"] != planned_sources(record):
        raise ValueError("campaign planning sources differ from the freeze's")
    if not FIT.is_file() or campaign["fit_sha256"] != digest(FIT):
        raise ValueError("campaign differs from the fit")
    if ({c: digest(part_dir(c)/"complete.json") for c in FIT_CELLS} != campaign["development_parts"]
            or {c: sealed_part(c)["receipt"] for c in FIT_CELLS} != campaign["development_receipts"]):
        raise ValueError("the b-c parts differ from those the campaign opened with")
    for c in FIT_CELLS:
        check_part(c, freeze_digest)
    check_fit()
    if any(e.get("campaign_sha256") != found for e in stage_log() if e["stage"] == "evaluate-cell"):
        raise ValueError("an evaluation stage ran under a different campaign")
    return campaign, found


def admit_evaluation(cell, freeze_digest, committed):
    """Shared admission of an evaluation cell: a valid campaign, d..cell-1 sealed in order with the campaign's fit, no
    later cell attempted, and the cell's live source listing and downloader rows equal to the campaign's."""
    campaign, found = validate_campaign(freeze_digest, committed)
    at = EVAL_CELLS.index(cell)
    for c in EVAL_CELLS[:at]:
        if not (part_dir(c)/"complete.json").is_file():
            raise ValueError(f"evaluate d-h in order: {c} has no sealed part before {cell}")
        check_part(c, freeze_digest, campaign["fit_sha256"], found)
    later = EVAL_CELLS[at + 1:]
    if any(e["cell"] in later for e in stage_log()) or any((STAGED/c).exists() for c in later):
        raise ValueError(f"evaluate d-h in order: a cell after {cell} was already attempted")
    if source_identity(cell) != campaign["sources"][cell]:
        raise ValueError(f"{cell} source listing or input manifest differs from the campaign's")
    return campaign, found


def planned_sources(record):
    return {c: record["chains"]["cpu"]["evidence_sha256"][f"funnel-local/{c}/candidate-binding.json"] for c in EVAL_CELLS}


def check_stage(stage, cell, fit_path):
    """Called by run.py --stage: only the live, locked stage entry may score this cell, once."""
    freeze_digest = verify_staged()
    token, entries = os.environ.get(TOKEN), stage_log()
    if (not token or not entries or entries[-1].get("token_sha256") != token_digest(token)
            or (entries[-1]["stage"], entries[-1]["cell"]) != (stage, cell) or part_dir(cell).exists()):
        raise ValueError("staged stages score only through cpu_protocol.py stage")
    refused = "staged stages score only while holding the inherited claim lock"
    try:
        fd = int(os.environ[LOCK_FD])
        held = os.fstat(fd)
    except (KeyError, ValueError, OSError):
        raise ValueError(refused) from None
    if (held.st_dev, held.st_ino) != (os.stat(LOCK).st_dev, os.stat(LOCK).st_ino):
        raise ValueError(refused)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError(refused) from None
    os.register_at_fork(after_in_child=lambda: os.close(fd))
    entry = entries[-1]
    if entry["receipt"] != receipt(cell) or entry["freeze_sha256"] != freeze_digest:
        raise ValueError(f"{cell} audit receipt or freeze changed after the stage claim")
    if stage == "evaluate-cell":
        # The launcher's admission, repeated by the scorer against the campaign evidence it claimed under.
        if campaign_evidence(entry.get("campaign_evidence")) != entry.get("campaign_sha256"):
            raise ValueError("the committed campaign differs from the stage claim's")
        campaign, _ = admit_evaluation(cell, freeze_digest, entry["campaign_sha256"])
        if (Path(fit_path).resolve() != FIT.resolve() or digest(FIT) != campaign["fit_sha256"]
                or entry.get("fit_sha256") != campaign["fit_sha256"]):
            raise ValueError("evaluation must use the campaign's fit")
        check_sources(cell)
    elif FIT.exists() or CAMPAIGN.exists():
        raise ValueError("a fit stage cannot score after the fit is reduced or the campaign opened")
    try:
        with (STAGED/cell/f"attempt-{entry['attempt']}"/"scorer").open("x") as f:
            f.write(f"{os.getpid()}\n")
    except FileExistsError:
        raise ValueError("this stage token was already used") from None
    except FileNotFoundError:
        raise ValueError("the claimed stage attempt directory is missing") from None
    return freeze_digest, "cpu-staged"


def mark_stage_opened(stage, cell):
    """run.py calls this after its loaded counts match the audit, before scoring."""
    entry = stage_log()[-1]
    if (entry["stage"], entry["cell"]) != (stage, cell) or entry["receipt"] != receipt(cell):
        raise ValueError(f"{cell} audit receipt changed during the stage; nothing was scored")
    work = STAGED/cell/f"attempt-{entry['attempt']}"
    with (work/"opened").open("x") as f:
        f.write(datetime.now(timezone.utc).isoformat() + "\n")
        f.flush()
        os.fsync(f.fileno())
    fsync_dir(work)


GB = 1 << 30


MOUNTS, SYS_BLOCK = "/proc/self/mounts", "/sys/block"


def backing(path):
    """(st_dev, image) of the file system that physically stores path: for a loop mount, the device of its backing
    image (the zstd loops /srv/rnd/z on root and /srv/rnd/zd on /data); otherwise path's own device and None."""
    real, best = os.path.realpath(path), None
    unescape = lambda s: re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)
    for line in Path(MOUNTS).read_text().splitlines():
        fields = line.split()
        if len(fields) >= 2:
            source, point = unescape(fields[0]), unescape(fields[1])
            if (real == point or real.startswith(point.rstrip("/") + "/")) and (best is None or len(point) >= len(best[1])):
                best = (source, point)
    loop = re.fullmatch(r"/dev/(loop[0-9]+)", best[0]) if best else None
    if loop:
        image = (Path(SYS_BLOCK)/loop.group(1)/"loop"/"backing_file").read_text().strip()
        return os.stat(image).st_dev, image
    return os.stat(path).st_dev, None


HOST_LIMITS = ("DATA_MIN_FREE_GB", "DATA_MAX_USED_GB", "ROOT_MAX_USED_PCT")


def host_limits():
    """The machine limits .agents/check-limits.sh enforces, read the same way from ROOT/.agents/hosts/<hostname -s>.env
    (ONE_REPORT_HOST_LIMITS names another file, for tests): DATA_PATH (default /data), DATA_MIN_FREE_GB and
    DATA_MAX_USED_GB (GiB, as df -BG reports them) and ROOT_MAX_USED_PCT. A missing file or a missing, non-numeric,
    non-finite or negative limit raises ValueError, so the disk gate fails closed."""
    path = Path(os.environ.get("ONE_REPORT_HOST_LIMITS")
                or ROOT/".agents"/"hosts"/f"{socket.gethostname().split('.')[0]}.env")
    try:
        text = path.read_text()
    except OSError as e:
        raise ValueError(f"no host limits file ({e})")
    found = {}
    for line in text.splitlines():
        k, sep, v = line.split("#", 1)[0].strip().removeprefix("export ").partition("=")
        if sep:
            found[k.strip()] = v.strip().strip("'\"")
    limits = {"DATA_PATH": found.get("DATA_PATH") or "/data"}
    for k in HOST_LIMITS:
        try:
            limits[k] = float(found[k])
        except (KeyError, ValueError):
            raise ValueError(f"{path} lacks a numeric {k}")
        if not (0 <= limits[k] < float("inf")):
            raise ValueError(f"{path}: {k}={found[k]} is not a finite non-negative number")
    return limits


LOOPS = {"/srv/rnd/zd": "/data/rnd/zdata.img", "/srv/rnd/z": "/srv/rnd/zspool.img"}   # mount point: backing image


def positive_setting(name, default, what):
    """A finite, positive number from the environment, or ValueError (codex/c-zd-review2.out item 2: inf, nan, 0 or a
    negative value would otherwise charge nothing, or nonsense, to a disk)."""
    raw = os.environ.get(name, default)
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"disk gate for {what}: {name}={raw!r} is not a number")
    if not (0 < value < float("inf")):
        raise ValueError(f"disk gate for {what}: {name}={raw!r} is not a finite positive number")
    return value


def expected_loop(path, what):
    """A path under one of the zstd loops' mount points (LOOPS) must be on that loop, backed by its image, as
    .state/jobs/zd-move.sh checks it; ValueError otherwise. Checked before any directory is created: zd is nofail, so
    an unmounted /srv/rnd/zd is a plain directory on root and the writes would land there (codex/c-zd-review2.out
    item 2)."""
    real = os.path.realpath(path)
    unescape = lambda s: re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)
    for point, image in sorted(LOOPS.items(), key=lambda kv: -len(kv[0])):
        if real != point and not real.startswith(point.rstrip("/") + "/"):
            continue
        sources = [unescape(f[0]) for f in (l.split() for l in Path(MOUNTS).read_text().splitlines())
                   if len(f) >= 2 and unescape(f[1]) == point]
        if not sources:
            raise ValueError(f"disk gate for {what}: {path} is under {point}, which is not mounted")
        loop = re.fullmatch(r"/dev/(loop[0-9]+)", sources[-1])
        backing_file = (Path(SYS_BLOCK)/loop.group(1)/"loop"/"backing_file") if loop else None
        found = backing_file.read_text().strip() if backing_file and backing_file.exists() else None
        if found is None or os.path.realpath(found) != os.path.realpath(image):
            raise ValueError(f"disk gate for {what}: {point} is {sources[-1]} backed by {found!r}, not {image}")
        return point
    return None


def space_needed(needs, what):
    """needs: [(path, bytes, physical bytes)]. Paths on one file system share its free space. A path on a loop mount
    also charges its physical bytes to the file system holding the loop's image: the root disk (/srv/rnd/z) or /data
    (/srv/rnd/zd), whose free space must hold its direct writes plus the image growth.
    (Before 2026-12-13 any path under /srv/rnd/z, which also matched /srv/rnd/zd, was charged to root only.)
    The host limits bind (.state/codex/c-zd-review.out item 1, 2026-12-13): after the charge, the data file system
    (DATA_PATH) keeps at least DATA_MIN_FREE_GB free (or ONE_REPORT_DISK_MARGIN_GB if larger) and at most
    DATA_MAX_USED_GB used, and root stays at or below ROOT_MAX_USED_PCT of used + free (df's percentage, as
    check-limits.sh measures it); any other file system keeps ONE_REPORT_DISK_MARGIN_GB (10) free.
    Fails closed (codex/c-zd-review2.out item 2): the margin must be finite and positive, every charge finite, and a
    path under /srv/rnd/z or /srv/rnd/zd must be on that mounted loop with its expected image, all before anything is
    created."""
    try:
        limits = host_limits()
    except ValueError as e:
        raise ValueError(f"disk gate for {what}: {e}")
    margin = positive_setting("ONE_REPORT_DISK_MARGIN_GB", "10", what)*GB
    for path, size, physical in needs:                # before any mkdir: an unmounted loop must not send writes to root
        expected_loop(path, what)
        if not (0 <= size < float("inf") and 0 <= physical < float("inf")):
            raise ValueError(f"disk gate for {what}: non-finite charge for {path}")
    data_device = os.stat(limits["DATA_PATH"]).st_dev
    by_device, root_growth, problems = {}, 0, []
    root_device = os.stat("/").st_dev
    for path, size, physical in needs:
        path.mkdir(parents=True, exist_ok=True)
        device = os.stat(path).st_dev
        by_device.setdefault(device, [path, 0])[1] += size
        holder, image = backing(path)
        if holder == root_device:
            root_growth += physical
        elif image is not None:                       # a loop whose image lives on another disk, e.g. /data
            by_device.setdefault(holder, [Path(image).parent, 0])[1] += physical
    for device, (path, size) in by_device.items():
        usage = shutil.disk_usage(path)
        floor = max(margin, limits["DATA_MIN_FREE_GB"]*GB) if device == data_device else margin
        if usage.free < size + floor:
            problems.append(f"{path} needs {(size+floor)/GB:.0f} GB free on its file system"
                            + (f" (DATA_MIN_FREE_GB {limits['DATA_MIN_FREE_GB']:g} kept)" if device == data_device else ""))
        if device == data_device and usage.used + size > limits["DATA_MAX_USED_GB"]*GB:
            problems.append(f"{limits['DATA_PATH']} would have {(usage.used+size)/GB:.0f} GB used, over DATA_MAX_USED_GB "
                            f"{limits['DATA_MAX_USED_GB']:g}")
    root = shutil.disk_usage("/")
    share = (root.used + root_growth)/(root.used + root.free)
    if share > limits["ROOT_MAX_USED_PCT"]/100:
        problems.append(f"the root disk would exceed {limits['ROOT_MAX_USED_PCT']:g}% ({share:.0%})")
    if problems:
        raise ValueError(f"disk gate for {what}: " + "; ".join(problems))


def disk_gate(cell):
    """Refuse a stage, before it claims anything, if one cell's replay cannot fit. Estimates are from cell a
    (73 GB snapshot): the row spool is ~1.7x the audited snapshot (120 GB), the diagnostics spill beside it is
    taken as 0.2x (the finished diagnostics.json is 0.12x) and the part (diagnostics, records, journals) 0.2x
    (10.5 GB measured). ONE_REPORT_SCRATCH_COMPRESSION is the physical compression of the scratch filesystem (the
    zstd loop at /srv/rnd/z measured ~3x; default 1, i.e. none assumed). The gate runs after the cell's audit,
    which needs its own space; finalize has its own gate."""
    snapshot = snapshot_dir(cell, "cpu")
    size = sum(q.stat().st_size for q in snapshot.rglob("*") if q.is_file())
    scratch = Path(os.environ.get("ONE_REPORT_SCRATCH") or ROOT/".state")
    work = (1.7 + .2)*size
    compression = positive_setting("ONE_REPORT_SCRATCH_COMPRESSION", "1", cell)   # inf would charge 0 bytes
    space_needed([(scratch, work, work/compression), (STAGED, .2*size, .2*size)], cell)


def exclude_single_pass():
    if CLAIM.exists() or CONFIRMATION.exists():
        raise ValueError("a single-pass confirmation exists; staged confirmation is excluded")


def stage(kind, cell, retry=None, campaign_commit=None):
    """Run one stage: kind "fit" (b, c) or "evaluate" (d..h, after open-campaign, with the campaign evidence
    commit). Every check that can refuse runs before the claim is logged."""
    run_stage = dict(fit="fit-cell", evaluate="evaluate-cell")[kind]
    if cell not in (FIT_CELLS if kind == "fit" else EVAL_CELLS):
        raise ValueError(f"{kind} does not take cell {cell}")
    if (kind == "evaluate") != (campaign_commit is not None):
        raise ValueError("evaluate needs --campaign-evidence (the campaign evidence commit); fit takes none")
    freeze_digest = verify_staged()
    with exclusive() as lock:
        # Under the lock, so a concurrent single pass and this stage cannot both pass the mode exclusion.
        exclude_single_pass()
        if kind == "fit" and (FIT.exists() or CAMPAIGN.exists()):
            raise ValueError("the fit is already reduced")
        if part_dir(cell).exists():
            raise FileExistsError(part_dir(cell))
        campaign_sha256 = campaign_evidence(campaign_commit) if kind == "evaluate" else None
        campaign = admit_evaluation(cell, freeze_digest, campaign_sha256)[0] if kind == "evaluate" else None
        if not STAGED.exists():
            STAGED.mkdir()
            fsync_dir(RESULTS)
        if not (STAGED/cell).exists():
            (STAGED/cell).mkdir()
            fsync_dir(STAGED)
        for left in sorted((STAGED/cell).glob("attempt-*")):
            preserve_stage(left, cell, "abandoned: the stage process ended abruptly")
        entries = stage_log()
        mine = [e for e in entries if e["cell"] == cell]
        if mine and (retry is None or not retry.strip()):
            raise ValueError(f"{cell} was attempted before; --retry needs a reason")
        if not mine and retry is not None:
            raise ValueError(f"--retry needs an earlier attempt of {cell}")
        if kind == "evaluate":
            check_sources(cell)  # before the audit: a re-fetched listing can be consistent with a new audit
        protocol.audited(cell)  # validate the receipt against its snapshot before binding it
        disk_gate(cell)
        current = receipt(cell)
        fit_sha256 = campaign["fit_sha256"] if campaign else None
        opened = [e for e in mine if (STAGED/cell/f"failed-{e['attempt']}"/"opened").exists()]
        if opened and current != opened[0]["receipt"]:
            raise ValueError(f"{cell} audit receipt changed after its outcomes were opened")
        if opened and (freeze_digest, fit_sha256, campaign_sha256) != (
                opened[0]["freeze_sha256"], opened[0]["fit_sha256"], opened[0].get("campaign_sha256")):
            raise ValueError(f"{cell} freeze, fit or campaign changed after its outcomes were opened")
        token = secrets.token_hex(32)
        attempt = len(mine) + 1
        entry = dict(utc=datetime.now(timezone.utc).isoformat(), stage=run_stage, cell=cell, attempt=attempt,
                     retry=retry, freeze_sha256=freeze_digest, receipt=current, fit_sha256=fit_sha256,
                     campaign_sha256=campaign_sha256, campaign_evidence=campaign_commit, token_sha256=token_digest(token))
        write_log(STAGE_LOG, entries + [entry])
        work = STAGED/cell/f"attempt-{attempt}"
        work.mkdir(mode=0o700)
        fsync_dir(STAGED/cell)  # the attempt (and later its opened marker) survives a crash before scoring
        out = work/"part"
        env = {k: v for k, v in os.environ.items() if k not in ("ONE_REPORT_CHECKPOINT", TOKEN, LOCK_FD)}
        env.update(ONE_REPORT_RESOURCE="cpu", **{TOKEN: token, LOCK_FD: str(lock.fileno())})
        try:
            subprocess.run([sys.executable, "-B", EXPERIMENT/"run.py", "--phase", "confirm", "--stage", run_stage,
                            "--local-extraction", str(snapshot_dir(cell, "cpu")), "--out", out,
                            *(["--fit", str(FIT)] if kind == "evaluate" else [])],
                           check=True, env=env, pass_fds=(lock.fileno(),))
            part = read(out/"part.json")
            if (part["cell"], part["stage"], part["freeze_sha256"]) != (cell, run_stage, freeze_digest):
                raise ValueError("stage output belongs to a different stage or freeze")
            protocol.audited(cell)  # rehash the snapshot after use: the replayed files were the audited ones
            if receipt(cell) != current or verify_staged() != freeze_digest:
                raise ValueError("receipt or freeze changed during the stage")
            if kind == "evaluate":
                if part.get("fit_sha256") != fit_sha256 or digest(CAMPAIGN) != campaign_sha256:
                    raise ValueError("the evaluation part used a different fit or campaign")
                check_sources(cell)
            files = [q for q in out.rglob("*") if q.is_file()]
            for q in files:  # the payload is durable before the part is sealed and published
                with q.open("rb+") as f:
                    os.fsync(f.fileno())
            writejson(out/"complete.json", dict(cell=cell, stage=run_stage, attempt=attempt, receipt=current,
                      freeze_sha256=freeze_digest, files=protocol.hashes(out, files)))
            with (out/"complete.json").open("rb+") as f:
                os.fsync(f.fileno())
            for directory in sorted({q.parent for q in files} | {out}, key=lambda d: -len(d.parts)):
                fsync_dir(directory)
        except BaseException as error:
            preserve_stage(work, cell, repr(error))
            raise
        out.rename(part_dir(cell))
        fsync_dir(STAGED/cell)
        fsync_dir(work)
        for marker in ("scorer", "opened"):
            (work/marker).unlink()
        work.rmdir()
        fsync_dir(STAGED/cell)
    return part_dir(cell)


def preserve_stage(work, cell, error):
    attempt = int(work.name.rsplit("-", 1)[1])
    if not (work/"attempt.json").exists():
        writejson(work/"attempt.json", dict(cell=cell, attempt=attempt, error=error,
                  files=protocol.hashes(work, [q for q in work.rglob("*") if q.is_file()])))
    work.rename(STAGED/cell/f"failed-{attempt}")


def derived_fit():
    """The fit reduced from the sealed b and c parts, in its JSON form."""
    import run
    parts = []
    for cell in FIT_CELLS:
        sealed_part(cell)
        parts.append(read(part_dir(cell)/"fit-contribution.json"))
    return json.loads(json.dumps(run.reduce_fit(parts, PROFILES["cpu"])))


def check_fit():
    # Compare canonical JSON text, not Python values: 1 == 1.0 would let a float grid index through.
    canonical = lambda value: json.dumps(value, sort_keys=True)
    if canonical(read(FIT)) != canonical(derived_fit()):
        raise ValueError("fit.json is not the reduction of the sealed b and c parts")


def reduce_staged_fit():
    freeze_digest = verify_staged()
    with exclusive():
        exclude_single_pass()
        for c in FIT_CELLS:
            check_part(c, freeze_digest)
        publish_json(FIT, derived_fit())
    return FIT


def open_campaign(evidence_commit, review_commit):
    """The single opening of d-h: binds the freeze, the fit and the b-c parts before any d-h outcome is scored.
    The d-h candidates, bindings, extraction recipe and manifest prefix are fixed by the freeze chain, and so are
    each cell's source listing and input manifest rows (source_identity): the live ones must still equal them here,
    and each evaluation stage checks them again. ops/cpu-confirm.sh open passes the freeze evidence commit and the
    commit recording its review (both required and validated: freeze_evidence), which the campaign keeps."""
    freeze_digest = verify_staged()
    freeze_evidence(evidence_commit, review_commit)
    with exclusive():
        exclude_single_pass()
        if CAMPAIGN.exists():
            raise FileExistsError(CAMPAIGN)
        freeze_evidence(evidence_commit, review_commit)   # under the lock, immediately before publication
        frozen = read(FREEZE)["record"]
        for c in FIT_CELLS:
            check_part(c, freeze_digest)
        check_fit()
        if any(e["stage"] == "evaluate-cell" for e in stage_log()):
            raise ValueError("an evaluation stage was logged before the campaign opened")
        live = source_identities()
        changed = [c for c in EVAL_CELLS if live[c] != frozen["source_identity"][c]]
        if changed:
            raise ValueError(f"source listing or input manifest of {', '.join(changed)} differs from the freeze's")
        record = dict(utc=datetime.now(timezone.utc).isoformat(), freeze_sha256=freeze_digest, fit_sha256=digest(FIT),
                      development_parts={c: digest(part_dir(c)/"complete.json") for c in FIT_CELLS},
                      development_receipts={c: sealed_part(c)["receipt"] for c in FIT_CELLS},
                      evaluation_cells=list(EVAL_CELLS), planned_sources=planned_sources(frozen),
                      sources=frozen["source_identity"], evidence_commit=evidence_commit, review_commit=review_commit)
        publish_json(CAMPAIGN, record)
    return CAMPAIGN


def ready(cell, campaign_commit=None, audit=False):
    """Every check a stage of this cell makes before its claim, without claiming: for ops/cpu-confirm.sh before it
    downloads, audits or scores. With audit, the cell's published audit is validated too (and, for d-h, read the
    campaign's sources)."""
    freeze_digest = verify_staged()
    if cell not in STAGE_KIND:
        raise ValueError(f"no stage takes cell {cell}")
    exclude_single_pass()
    if part_dir(cell).exists():
        raise FileExistsError(part_dir(cell))
    if cell in FIT_CELLS:
        if campaign_commit is not None:
            raise ValueError("a fit cell takes no campaign evidence")
        if FIT.exists() or CAMPAIGN.exists():
            raise ValueError("the fit is already reduced")
    else:
        if campaign_commit is None:
            raise ValueError("an evaluation cell needs --campaign-evidence (the campaign evidence commit)")
        admit_evaluation(cell, freeze_digest, campaign_evidence(campaign_commit))
    if audit:
        protocol.audited(cell)
        if cell in EVAL_CELLS:
            check_sources(cell)
    return freeze_digest


def staged_state(campaign_commit=None):
    """verify-staged: the light freeze verification and every staged record that exists (sealed parts against the
    stage log, the fit, the campaign, d-h order), without any cell's snapshot, so it still runs after cold rotation.
    Returns digests only: no outcome is read. Without campaign evidence it is a local verification (labelled so), as
    `ops/cpu-confirm.sh open` records it before the campaign commit exists; once any evaluation attempt exists, it
    needs the committed campaign evidence."""
    freeze_digest = verify_staged()
    if campaign_commit is None and (any(e["cell"] in EVAL_CELLS for e in stage_log())
                                    or any((STAGED/c).exists() for c in EVAL_CELLS)):
        raise ValueError("evaluation attempts exist: verify-staged needs --campaign-evidence (the campaign evidence commit)")
    state = dict(verification="local" if campaign_commit is None else "committed",
                 freeze_sha256=freeze_digest, revision=read(FREEZE)["record"]["chains"]["cpu"]["revision"],
                 parts={}, receipts={}, fit_sha256=None, campaign_sha256=None,
                 stage_log_sha256=digest(STAGE_LOG) if STAGE_LOG.exists() else None)
    for c in FIT_CELLS:
        if part_dir(c).exists():
            state["receipts"][c] = check_part(c, freeze_digest)["receipt"]
            state["parts"][c] = digest(part_dir(c)/"complete.json")
    if FIT.exists():
        check_fit()
        state["fit_sha256"] = digest(FIT)
    campaign = None
    if CAMPAIGN.exists():
        committed = campaign_evidence(campaign_commit) if campaign_commit is not None else None
        campaign, state["campaign_sha256"] = validate_campaign(freeze_digest, committed)
        state.update(evidence_commit=campaign["evidence_commit"], review_commit=campaign["review_commit"])
    elif campaign_commit is not None:
        raise ValueError("open the campaign before evaluating d-h")
    gap = None
    for c in EVAL_CELLS:
        if not part_dir(c).exists():
            gap = gap or c
            continue
        if campaign is None or gap:
            raise ValueError(f"evaluate d-h in order: {c} is sealed but {gap or 'the campaign'} is not")
        state["receipts"][c] = check_part(c, freeze_digest, campaign["fit_sha256"], state["campaign_sha256"])["receipt"]
        state["parts"][c] = digest(part_dir(c)/"complete.json")
    return state


def concatenate(paths, target):
    with target.open("wb") as out:
        for path in paths:
            with path.open("rb") as f:
                shutil.copyfileobj(f, out, 1 << 20)


def merge_diagnostics(paths, target):
    """Stream per-cell diagnostics ({"x": ...}) into one object in cell order, as write_diagnostics writes it."""
    head, tail = b"{\n", b"\n}\n"
    with target.open("wb") as out:
        out.write(head)
        for n, path in enumerate(paths):
            size = path.stat().st_size
            with path.open("rb") as f:
                if f.read(len(head)) != head:
                    raise ValueError(f"unexpected diagnostics layout in {path}")
                f.seek(size - len(tail))
                if f.read() != tail:
                    raise ValueError(f"unexpected diagnostics layout in {path}")
                f.seek(len(head))
                if n:
                    out.write(b",\n")
                remaining = size - len(head) - len(tail)
                while remaining:
                    block = f.read(min(remaining, 1 << 20))
                    out.write(block)
                    remaining -= len(block)
        out.write(tail)


class RecordsUnpickler(__import__("pickle").Unpickler):
    """run.py pickles its records while running as __main__; its classes live in the run module."""
    def find_class(self, module, name):
        return super().find_class("run" if module == "__main__" else module, name)


FINAL_FILES = {"decisions.json", "cpu/ledger.ndjson", "cpu/issues.ndjson", "cpu/closes.ndjson", "cpu/diagnostics.json",
               "cpu/development.json", "cpu/summary.json", "cpu/report.md", "cpu/protocol.json"}   # besides confirmation.json


def verify_confirmation(campaign_commit):
    """The published results/confirmation for this committed campaign: the campaign evidence, the freeze and campaign
    digests, the fit, all seven sealed part digests, and every file hash in the final seal (no file missing, added or
    changed; the file set is the finalizer's own, FINAL_FILES, independent of the seal's list). finalize's last step and `verify-final` (ops/cpu-confirm.sh finalize, for an existing result too) both
    run it. Returns the digest of confirmation.json."""
    freeze_digest = verify_staged()
    committed = campaign_evidence(campaign_commit)
    campaign, campaign_sha256 = validate_campaign(freeze_digest, committed)
    seal = CONFIRMATION/"confirmation.json"
    if CONFIRMATION.is_symlink() or not CONFIRMATION.is_dir() or seal.is_symlink() or not seal.is_file():
        raise ValueError("results/confirmation holds no final seal")
    for c in EVAL_CELLS:
        check_part(c, freeze_digest, campaign["fit_sha256"], campaign_sha256)
    record = read(seal)
    expected = dict(scope="cpu-staged", freeze_sha256=freeze_digest, campaign_sha256=campaign_sha256,
                    campaign_evidence=campaign_commit, fit_sha256=campaign["fit_sha256"],
                    parts={c: digest(part_dir(c)/"complete.json") for c in FIT_CELLS + EVAL_CELLS})
    wrong = sorted(k for k, v in expected.items() if record.get(k) != v)
    if wrong:
        raise ValueError(f"the final seal differs from this campaign and its parts: {', '.join(wrong)}")
    found = list(CONFIRMATION.rglob("*"))
    if any(q.is_symlink() for q in found):
        raise ValueError("results/confirmation holds a symbolic link")
    published = [q for q in found if q.is_file() and q != seal]
    names = {str(q.relative_to(CONFIRMATION)) for q in published}
    if names != FINAL_FILES or set(record.get("files") or {}) != FINAL_FILES:   # the finalizer's set, not the seal's
        missing, extra = sorted(FINAL_FILES - names), sorted(names - FINAL_FILES)
        raise ValueError(f"results/confirmation does not hold the finalizer's files: missing {missing}, extra {extra}")
    if record.get("files") != protocol.hashes(CONFIRMATION, published):
        raise ValueError("results/confirmation differs from the file hashes in its final seal")
    return digest(seal)


def finalize(campaign_commit):
    """Assemble the sealed d-h parts, report once, evaluate once, publish results/confirmation, then verify it as
    verify-final does."""
    freeze_digest = verify_staged()
    if CONFIRMATION.exists():
        raise FileExistsError(CONFIRMATION)
    committed = campaign_evidence(campaign_commit)
    campaign, campaign_sha256 = validate_campaign(freeze_digest, committed)   # the checks every evaluation stage made
    parts = {c: sealed_part(c) for c in FIT_CELLS + EVAL_CELLS}
    for c in EVAL_CELLS:
        check_part(c, freeze_digest, campaign["fit_sha256"], campaign_sha256)
    meta = {c: read(part_dir(c)/"part.json") for c in parts}
    copies = sum((part_dir(c)/name).stat().st_size for c in FIT_CELLS + EVAL_CELLS for name in
                 ["diagnostics.json"] + (["ledger.ndjson", *meta[c]["journals"].values()] if c in EVAL_CELLS else []))
    space_needed([(RESULTS, 1.1*copies, 1.1*copies)], "finalize")  # its assembled copy of every diagnostics and journal
    fit = read(FIT)
    profile = PROFILES["cpu"]
    with exclusive(), TemporaryDirectory(dir=RESULTS, prefix=".staged-final-") as tmp:
        if CONFIRMATION.exists():   # under the lock, before anything is computed: finalize publishes once
            raise FileExistsError(CONFIRMATION)
        out = Path(tmp)/"confirmation"
        target = out/"cpu"
        target.mkdir(parents=True)
        for name in ("ledger.ndjson", "issues.ndjson", "closes.ndjson"):
            source = [part_dir(c)/(meta[c]["journals"][name.split(".")[0]] if name != "ledger.ndjson" else name)
                      for c in EVAL_CELLS]
            concatenate(source, target/name)
        merge_diagnostics([part_dir(c)/"diagnostics.json" for c in FIT_CELLS + EVAL_CELLS], target/"diagnostics.json")
        records, coverage = [], []
        for c in EVAL_CELLS:
            with (part_dir(c)/"records.pickle").open("rb") as f:
                saved = RecordsUnpickler(f).load()
            if saved["cell"] != c:
                raise ValueError(f"records part for {c} holds {saved['cell']}")
            records += saved["records"]
            coverage += saved["coverage"]
        development = dict(fit["counts"])
        writejson(target/"development.json", dict(resource=profile.name, unit=profile.unit, cells=development))
        fingerprint = sha256(json.dumps([[c, meta[c]["input_sha256"]] for c in FIT_CELLS + EVAL_CELLS]).encode()).hexdigest()
        with TemporaryDirectory(dir=RESULTS) as scratch:
            stats.report(Path(scratch), profile.grid[fit["pooled"]], records, coverage, DRAWS, False, fingerprint,
                         "confirm", archived=True, development=development,
                         input_audit={c: meta[c]["audit_by_week"] for c in FIT_CELLS + EVAL_CELLS},
                         journals=dict(issues="issues.ndjson", closes="closes.ndjson"),
                         variants=dict(pdt=False, full_hours=False, shorter=False))
            for name in ("summary.json", "report.md"):
                (Path(scratch)/name).replace(target/name)
        writejson(target/"protocol.json", dict(freeze_sha256=freeze_digest, scope="cpu-staged"))
        subprocess.run([sys.executable, "-B", EXPERIMENT/"amended_eval.py", "--cpu", "cpu/ledger.ndjson",
                        "--cells", ",".join(DECISION_CELLS), "--draws", str(DRAWS), "--out", "decisions.json"],
                       check=True, cwd=out, env=dict(os.environ, ONE_REPORT_RESOURCE="cpu"))
        decisions = read(out/"decisions.json")
        if decisions["cells"] != sorted(DECISION_CELLS):
            raise ValueError("decision record covers different cells")
        if verify_staged() != freeze_digest or any(sealed_part(c) != parts[c] for c in parts):
            raise ValueError("freeze or parts changed during finalization")
        if digest(CAMPAIGN) != campaign_sha256:
            raise ValueError("the campaign changed during finalization")
        files = [q for q in out.rglob("*") if q.is_file()]
        writejson(out/"confirmation.json", dict(scope="cpu-staged", freeze_sha256=freeze_digest,
                  campaign_sha256=campaign_sha256, campaign_evidence=campaign_commit, fit_sha256=campaign["fit_sha256"],
                  parts={c: digest(part_dir(c)/"complete.json") for c in parts},
                  input_sha256_definition="sha256 of [[cell, row digest], ...] in b..h order",
                  primary=decisions["primary"],
                  sequence=[(c["contrast"], c["status"]) for c in decisions["contrasts"]],
                  files=protocol.hashes(out, files)))
        out.rename(CONFIRMATION)
    verify_confirmation(campaign_commit)
    return CONFIRMATION


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    lock = commands.add_parser("freeze")
    lock.add_argument("--approved-amendment-sha256", required=True)
    lock.add_argument("--development-record", type=Path, required=True)
    commands.add_parser("verify")
    commands.add_parser("precision", help="write the confirmatory contrast's planning projection")
    go = commands.add_parser("confirm")
    go.add_argument("--retry", help="reason for repeating an interrupted confirmation")
    step = commands.add_parser("stage", help="staged confirmation: one cell")
    step.add_argument("kind", choices=["fit", "evaluate"])
    step.add_argument("cell")
    step.add_argument("--retry", help="reason for repeating an earlier attempt of this cell")
    step.add_argument("--campaign-evidence", help="evaluate: the campaign evidence commit")
    commands.add_parser("reduce-fit")
    opening = commands.add_parser("open-campaign")
    opening.add_argument("--evidence-commit", required=True, help="the commit holding the freeze evidence packet")
    opening.add_argument("--review-commit", required=True, help="the commit adding the freeze review")
    check = commands.add_parser("ready", help="a stage's admission checks for CELL, without a claim")
    check.add_argument("cell")
    check.add_argument("--campaign-evidence", help="d-h: the campaign evidence commit")
    check.add_argument("--audit", action="store_true", help="also validate the cell's published audit")
    state = commands.add_parser("verify-staged", help="verify the freeze (light) and every staged record; JSON digests")
    state.add_argument("--campaign-evidence", help="require the live campaign to be this commit's")
    final = commands.add_parser("finalize")
    final.add_argument("--campaign-evidence", required=True, help="the campaign evidence commit")
    final_check = commands.add_parser("verify-final", help="verify results/confirmation against the committed campaign")
    final_check.add_argument("--campaign-evidence", required=True, help="the campaign evidence commit")
    args = parser.parse_args(argv)
    if args.command == "stage" and args.kind == "evaluate" and not args.campaign_evidence:
        parser.error("stage evaluate needs --campaign-evidence")
    if args.command == "freeze":
        print(freeze(args.approved_amendment_sha256, args.development_record))
    elif args.command == "precision":
        print(write_precision())
    elif args.command == "verify":
        print(*verify_freeze())
    elif args.command == "stage":
        print(stage(args.kind, args.cell, args.retry, args.campaign_evidence))
    elif args.command == "reduce-fit":
        print(reduce_staged_fit())
    elif args.command == "open-campaign":
        print(open_campaign(args.evidence_commit, args.review_commit))
    elif args.command == "ready":
        print(ready(args.cell, args.campaign_evidence, args.audit))
    elif args.command == "verify-staged":
        print(json.dumps(staged_state(args.campaign_evidence), sort_keys=True))
    elif args.command == "finalize":
        print(finalize(args.campaign_evidence))
    elif args.command == "verify-final":
        print(verify_confirmation(args.campaign_evidence))
    else:
        print(confirm(args.retry))


if __name__ == "__main__":
    main()
