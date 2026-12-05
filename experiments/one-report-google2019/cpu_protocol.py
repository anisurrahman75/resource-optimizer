"""CPU-scope protocol freeze and confirmation (research/design/amendment-autopilot-primary.md).

Memory is deferred, so the confirmatory sequence is CPU only and protocol.py (protected) cannot freeze or confirm
it: its freeze and confirmation iterate every resource profile. This module reuses protocol.py's CPU freeze chain
and writes the same canonical record path, results/protocol-freeze.json, with an explicit schema and scope, so
only one freeze of either kind can exist. The record also binds the amendment, the locked E-class table, the
amended evaluator and a dated development record; the maintainer supplies the amendment digest they approved.

    python3 -B cpu_protocol.py freeze --approved-amendment-sha256 HEX --development-record PATH
    python3 -B cpu_protocol.py verify
    python3 -B cpu_protocol.py confirm [--retry REASON]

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
                files=files, rule=rule(), development_record=dict(path=relative(dev), sha256=digest(dev)))


def freeze(approved_amendment, development_record):
    if FREEZE.exists():
        raise FileExistsError(FREEZE)
    if PROFILE.name != "cpu":
        raise ValueError("the CPU-scope freeze runs with ONE_REPORT_RESOURCE=cpu")
    record = freeze_inputs(development_record)
    if approved_amendment != record["files"][relative(AMENDMENT)]:
        raise ValueError("supply the maintainer-approved amendment SHA-256")
    record.update(approved_amendment_sha256=approved_amendment, downloader_manifest=source_manifest_prefix(),
                  frozen_utc=datetime.now(timezone.utc).isoformat(),
                  dirty=bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=EXPERIMENT)))
    with TemporaryDirectory(dir=RESULTS) as tmp:
        staged = Path(tmp)/"record"
        writejson(staged, dict(record=record, sha256=checksum(record)))
        os.link(staged, FREEZE)  # atomic, never replaces an existing freeze of either kind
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
    if CONFIRMATION.exists():
        raise FileExistsError(CONFIRMATION)
    with exclusive() as lock:
        if CONFIRMATION.exists():
            raise FileExistsError(CONFIRMATION)
        for left in sorted(RESULTS.glob(".confirm-attempt-*")):  # killed before its handler ran
            preserve(left, int(left.name.rsplit("-", 1)[1]), "abandoned: the confirming process ended abruptly")
        token = secrets.token_hex(32)
        attempt = claim(freeze_digest, retry, token)
        # Not a temporary directory: a failed attempt keeps its journals as evidence. Owner-only.
        work = attempt_dir(attempt)
        work.mkdir(mode=0o700)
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    lock = commands.add_parser("freeze")
    lock.add_argument("--approved-amendment-sha256", required=True)
    lock.add_argument("--development-record", type=Path, required=True)
    commands.add_parser("verify")
    go = commands.add_parser("confirm")
    go.add_argument("--retry", help="reason for repeating an interrupted confirmation")
    args = parser.parse_args(argv)
    if args.command == "freeze":
        print(freeze(args.approved_amendment_sha256, args.development_record))
    elif args.command == "verify":
        print(*verify_freeze())
    else:
        print(confirm(args.retry))


if __name__ == "__main__":
    main()
