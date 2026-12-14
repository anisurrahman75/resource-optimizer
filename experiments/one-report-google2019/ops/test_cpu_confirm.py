"""Offline rehearsal of ops/cpu-confirm.sh (codex freeze-runbook item 4): refusal and crash paths on a fixture
repository laid out like this one, with stubs for cpu_protocol.py, the protected download and provenance commands,
place_audit.py, phase-gate.sh, check-limits.sh and duckdb. Nothing outside a temporary directory is read or written.
The real cpu_protocol.py checks behind each wrapper command are rehearsed in test_protocol.py (staged).

    python3 -B -m unittest ops/test_cpu_confirm.py        (from the experiment directory)
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import unittest

OPS = Path(__file__).resolve().parent
EXPERIMENT = OPS.parent.name
CELLS = "bcdefgh"

STUB_PROTOCOL = r'''
"""Stub cpu_protocol.py: the staged records' layout, the checks the wrapper relies on, and STUB_STAGE modes."""
import hashlib, json, os, subprocess, sys
from pathlib import Path
EXP = Path(__file__).resolve().parent
R, W = EXP/"results", EXP.parents[1]
ST = R/"staged"
LOG = ST/"stages.log"
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def call(*a):
    with open(os.environ["STUB_CALLS"], "a") as f: f.write(" ".join(map(str, a)) + "\n")
def die(m): print(m, file=sys.stderr); sys.exit(1)
def arg(n): return sys.argv[sys.argv.index(n) + 1] if n in sys.argv else None
def part(c): return ST/c/"part"/"complete.json"
cmd, CE = sys.argv[1], arg("--campaign-evidence")
def git(*a): return subprocess.run(["git", *a], cwd=EXP, capture_output=True)
call("cpu_protocol", *sys.argv[1:])
if os.environ.get("ONE_REPORT_HOST_LIMITS"):
    call("limits", Path(os.environ["ONE_REPORT_HOST_LIMITS"]).read_text().replace("\n", ";"))
freeze = json.loads((R/"protocol-freeze.json").read_text())
if freeze["record"]["chains"]["cpu"]["revision"] != subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=EXP, text=True).strip():
    die("protocol freeze mismatch: chain revision")
campaign = ST/"campaign.json"
def committed():
    """The stub's stand-in for cpu_protocol.campaign_evidence (the formats are rehearsed in test_protocol.py)."""
    if not campaign.exists(): die("open the campaign before evaluating d-h")
    shown = git("show", f"{CE}:research/evidence/cpu-freeze-T/campaign.json")
    if shown.returncode or shown.stdout != campaign.read_bytes(): die("the live campaign.json differs from the committed campaign")
def admit(cell):
    if CE is None: die("needs --campaign-evidence")
    committed()
    for c in "defgh"[:"defgh".index(cell)]:
        if not part(c).exists(): die(f"evaluate d-h in order: {c} has no sealed part before {cell}")
def final_files(out):
    return {str(q.relative_to(out)): sha(q) for q in sorted(out.rglob("*")) if q.is_file() and q.name != "confirmation.json"}
if cmd == "verify-staged":
    if CE: committed()
    elif any((ST/c).exists() for c in "defgh"): die("evaluation attempts exist: verify-staged needs --campaign-evidence")
    parts = {c: sha(part(c)) for c in "bcdefgh" if part(c).exists()}
    print(json.dumps(dict(verification="committed" if CE else "local", freeze_sha256=freeze["sha256"], parts=parts,
                          receipts={c: "receipt-" + c for c in parts},
                          fit_sha256=sha(ST/"fit.json") if (ST/"fit.json").exists() else None,
                          campaign_sha256=sha(campaign) if campaign.exists() else None,
                          stage_log_sha256=sha(LOG) if LOG.exists() else None)))
elif cmd == "ready":
    cell = sys.argv[2]
    if part(cell).exists(): die("FileExistsError")
    if cell in "defgh": admit(cell)
    if "--audit" in sys.argv and not (R/"cpu"/f"extraction-audit-{cell}"/"linked").exists(): die("audit hashes differ: no snapshot link")
elif cmd == "stage":
    kind, cell, mode = sys.argv[2], sys.argv[3], os.environ.get("STUB_STAGE", "ok")
    if cell in "defgh": admit(cell)
    if mode == "refuse": die(f"disk gate for {cell}: refused")
    mine = [json.loads(l) for l in LOG.read_text().splitlines() if json.loads(l)["cell"] == cell] if LOG.exists() else []
    if mine and not arg("--retry"): die(f"{cell} was attempted before; --retry needs a reason")
    (ST/cell).mkdir(parents=True, exist_ok=True)
    n = len(mine) + 1
    with LOG.open("a") as f: f.write(json.dumps(dict(cell=cell, attempt=n, retry=arg("--retry"), campaign_evidence=CE)) + "\n")
    if mode == "fail-after-claim":
        (ST/cell/f"failed-{n}").mkdir()
        (ST/cell/f"failed-{n}"/"opened").write_text("x\n")
        die("CalledProcessError: the scorer failed after opening")
    (ST/cell/"part").mkdir()
    part(cell).write_text(json.dumps(dict(cell=cell, attempt=n)))
    if mode == "crash-after-publish":
        (ST/cell/f"attempt-{n}").mkdir()
        os.kill(os.getpid(), 9)
elif cmd == "reduce-fit":
    (ST/"fit.json").write_text('{"fit": 1}\n')
elif cmd == "open-campaign":
    if campaign.exists(): die("FileExistsError")
    review = git("show", arg("--review-commit") + ":research/evidence/cpu-freeze-T/review.json")
    if review.returncode or json.loads(review.stdout).get("decision") != "GO" or json.loads(review.stdout).get("evidence_commit") != arg("--evidence-commit"):
        die("review.json does not approve this evidence commit, execution revision and freeze")
    sources = {c: dict(source_inventory=sha(W/".state/inventory"/f"{c}-parquet.tsv"), input_manifest="m") for c in "defgh"}
    campaign.write_text(json.dumps(dict(evidence_commit=arg("--evidence-commit"), review_commit=arg("--review-commit"),
                                        sources=sources, freeze_sha256=freeze["sha256"]), sort_keys=True) + "\n")
elif cmd == "finalize":
    if CE is None: die("needs --campaign-evidence")
    committed()
    out = R/"confirmation"
    if out.exists(): die("FileExistsError")
    (out/"cpu").mkdir(parents=True)
    (out/"cpu"/"report.md").write_text("report\n")
    mode = os.environ.get("STUB_FINAL", "ok")
    seal = dict(scope="cpu-staged", campaign_evidence="0" * 40 if mode == "bad" else CE,
                parts={c: sha(part(c)) for c in "bcdefgh"}, files=final_files(out))
    (out/"confirmation.json").write_text(json.dumps(seal) + "\n")
    if mode == "crash-after-publish": os.kill(os.getpid(), 9)
elif cmd == "verify-final":
    # The stub's stand-in for cpu_protocol.verify_confirmation (rehearsed in test_protocol.py).
    if CE is None: die("needs --campaign-evidence")
    committed()
    out = R/"confirmation"
    if not (out/"confirmation.json").is_file(): die("results/confirmation holds no final seal")
    seal = json.loads((out/"confirmation.json").read_text())
    if seal.get("campaign_evidence") != CE or seal.get("parts") != {c: sha(part(c)) for c in "bcdefgh"}:
        die("the final seal differs from this campaign and its parts")
    if seal.get("files") != final_files(out): die("results/confirmation differs from the file hashes in its final seal")
    print(sha(out/"confirmation.json"))
else:
    die("stub: unknown command " + cmd)
'''

STUB_PLACE = r'''
import os, subprocess, sys
from pathlib import Path
a = sys.argv[1:]
with open(os.environ["STUB_CALLS"], "a") as f: f.write("place_audit " + " ".join(a) + "\n")
if a[0] == "--check-placement":
    sys.exit(3 if os.environ.get("STUB_PLACEMENT") == "refuse" else 0)
if a[0] == "--watch":
    if os.environ.get("STUB_WATCH_STOP") == a[1]:
        print(f"{a[1]} STOPPED: /data free below AUDIT_DATA_STOP_FREE_GIB; SIGTERM, SIGKILL after 10 s")
        sys.exit(3)
    sys.exit(subprocess.call(a[3:]))
if a[0] == "--reader":
    print(os.environ.get("STUB_READER", ""))
    sys.exit(0)
cell, log = a
audit = Path.cwd()/"results"/"cpu"/f"extraction-audit-{cell}"
if (audit/"passed.json").exists():          # the published-audit path: repair the link and record, revalidate
    (audit/"linked").write_text("repaired\n")
    sys.exit(0)
if f"done instance_usage {cell}" not in Path(log).read_text().split("\n"): sys.exit(3)
audit.mkdir(parents=True)
(audit/"passed.json").write_text('{"cell": "%s"}\n' % cell)
(audit/"linked").write_text("published\n")
'''

SHELL_STUBS = {
    ".agents/check-limits.sh": 'echo check-limits >> "$STUB_CALLS"; exit ${STUB_LIMITS:-0}',
    ".state/event-reacquisition/phase-gate.sh": 'echo "phase-gate $* limits=$(tr "\\n" ";" < "$PHASE_HOST_LIMITS")" >> "$STUB_CALLS"; exit ${STUB_GATE:-0}',
    ".state/bin/duckdb": "echo 1000",
    "data/google-clusterdata-2019/v3/fetch_usage.sh":
        'echo "fetch_usage $*" >> "$STUB_CALLS"; [ "${STUB_FETCH:-ok}" = ok ] || exit 1; echo "done instance_usage $1"',
    "data/google-clusterdata-2019/v3/verify_provenance": 'echo "verify_provenance $*" >> "$STUB_CALLS"',
    "data/google-clusterdata-2019/v3/usage_provenance.py": "# stub",
    "data/google-clusterdata-2019/v3/fetch.sh": "# stub",
    "data/google-clusterdata-2019/v3/droplist.sh": "# stub",
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Fixture:
    def __init__(self, base):
        self.base = base
        self.w = base/"w"
        self.x = self.w/"experiments"/EXPERIMENT
        self.r = self.x/"results"
        self.s = self.w/".state"
        self.calls = base/"calls.log"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("ONE_REPORT_", "AUDIT_", "STUB_", "GIT_"))}
        self.env.update(STUB_CALLS=str(self.calls), GIT_AUTHOR_NAME="fixture", GIT_AUTHOR_EMAIL="fixture@invalid",
                        GIT_COMMITTER_NAME="fixture", GIT_COMMITTER_EMAIL="fixture@invalid", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_CONFIG_NOSYSTEM="1")
        (self.x/"ops").mkdir(parents=True)
        shutil.copy(OPS/"cpu-confirm.sh", self.x/"ops")
        self.loop = base/"z"/"audit"
        self.mount = subprocess.run(["findmnt", "-n", "-o", "TARGET", "-T", str(base)], capture_output=True,
                                    text=True, check=True).stdout.strip()
        settings = (OPS/"cpu-confirm.env").read_text()        # the real settings, with the loop inside the fixture
        assert "export AUDIT_LOOP=/srv/rnd/z/audit " in settings and "export CONFIRM_READER_MOUNT=/srv/rnd/z\n" in settings
        (self.x/"ops"/"cpu-confirm.env").write_text(
            settings.replace("export AUDIT_LOOP=/srv/rnd/z/audit ", f"export AUDIT_LOOP={self.loop} ")
                    .replace("export CONFIRM_READER_MOUNT=/srv/rnd/z\n", f"export CONFIRM_READER_MOUNT={self.mount}\n"))
        (self.x/"cpu_protocol.py").write_text(STUB_PROTOCOL)
        place = self.s/"audit-launch"/"place_audit.py"
        place.parent.mkdir(parents=True)
        place.write_text(STUB_PLACE)
        for rel, body in SHELL_STUBS.items():
            path = self.w/rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("#!/bin/bash\n" + body + "\n")
            path.chmod(0o755)
        hosts = self.w/".agents/hosts"
        hosts.mkdir()
        (hosts/f"{socket.gethostname().split('.')[0]}.env").write_text(
            "DATA_PATH=/data\nDATA_MIN_FREE_GB=40\nDATA_MAX_USED_GB=353\nROOT_MAX_USED_PCT=80\n")
        (self.w/".gitignore").write_text(".state/\nexperiments/*/results/\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-qm", "method")
        rc, out = self.run("pin-tools")
        assert rc == 0, out
        self.git("add", "-A")
        self.git("commit", "-qm", "pin the operator tools")
        self.exec = self.git("rev-parse", "HEAD")
        (self.s/"inventory").mkdir()
        evidence = {}
        for c in "defgh":
            (self.s/"inventory"/f"{c}-parquet.tsv").write_text(f"{c}\tinstance_usage\tx.parquet.gz\tAAAA\t1\n")
            funnel = self.r/"funnel-local"/c
            funnel.mkdir(parents=True)
            (funnel/"candidates.parquet").write_bytes(f"union {c}".encode())
            evidence[f"funnel-local/{c}/candidates.parquet"] = sha(funnel/"candidates.parquet")
        record = dict(chains=dict(cpu=dict(revision=self.exec, evidence_sha256=evidence)))
        (self.r/"protocol-freeze.json").write_text(json.dumps(dict(record=record, sha256="f" * 64), sort_keys=True) + "\n")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.w, env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def run(self, *args, **stub):
        result = subprocess.run(["bash", str(self.x/"ops"/"cpu-confirm.sh"), *args], cwd=self.x,
                                env=dict(self.env, **stub), capture_output=True, text=True, timeout=120)
        return result.returncode, result.stdout + result.stderr

    def stub(self, *args):
        subprocess.run(["python3", "-B", "cpu_protocol.py", *args], cwd=self.x, env=self.env, check=True,
                       capture_output=True)

    def called(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def stages(self):
        return [line for line in self.called() if line.startswith("cpu_protocol stage ")]

    def evidence(self, review=dict(decision="GO"), extra=None):
        """The freeze evidence commit and its review commit on evidence/cpu-freeze-T, in their own worktree."""
        wt = self.base/"evidence"
        if not wt.exists():
            self.git("worktree", "add", "-q", "-b", "evidence/cpu-freeze-T", str(wt), self.exec)
            packet = wt/"research/evidence/cpu-freeze-T"
            packet.mkdir(parents=True)
            shutil.copy(self.r/"protocol-freeze.json", packet)
            (packet/"execution-revision.txt").write_text(self.exec + "\n")
            (packet/"freeze-record.sha256").write_text("f" * 64 + "\n")
            (packet/"protocol-freeze.json.sha256").write_text(f"{sha(self.r/'protocol-freeze.json')}  protocol-freeze.json\n")
            self.git("add", "-A", cwd=wt)
            self.git("commit", "-qm", "Record CPU freeze T", cwd=wt)
            self.evid = self.git("rev-parse", "HEAD", cwd=wt)
        packet = wt/"research/evidence/cpu-freeze-T"
        self.git("checkout", self.evid, "--", "research/evidence/cpu-freeze-T/protocol-freeze.json", cwd=wt)
        body = dict(evidence_commit=self.evid, execution_revision=self.exec, freeze_sha256="f" * 64,
                    reviewer="Codex", source=".state/codex/freeze-review.out", utc="2026-12-14T00:00:00Z")
        body.update(review)
        (packet/"review.json").write_text(json.dumps(body))
        for rel, text in (extra or {}).items():
            (wt/rel).write_text(text)
        self.git("add", "-A", cwd=wt)
        self.git("commit", "-qm", "Record the freeze review", cwd=wt)
        return self.evid, self.git("rev-parse", "HEAD", cwd=wt)

    def commit_campaign(self, extra=None):
        wt = self.base/"evidence"
        packet = wt/"research/evidence/cpu-freeze-T"
        for name in ("campaign.json", "campaign.json.sha256", "staged-digests.json"):
            shutil.copy(self.s/"cpu-confirm/campaign-packet"/name, packet)
        for rel, text in (extra or {}).items():
            (wt/rel).write_text(text)
        self.git("add", "-A", cwd=wt)
        self.git("commit", "-qm", "Record the campaign", cwd=wt)
        return self.git("rev-parse", "HEAD", cwd=wt)

    def seal_development(self):
        for cell in "bc":
            rc, out = self.run("fit", cell)
            assert rc == 0, out
        self.stub("reduce-fit")


class CpuConfirm(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.f = Fixture(Path(tmp.name))

    def refused(self, args, message, **stub):
        rc, out = self.f.run(*args, **stub)
        self.assertEqual(rc, 3, out)
        self.assertIn(message, out)
        return out

    def test_revision_tree_and_tools_are_pinned(self):
        f = self.f
        settings = f.x/"ops/cpu-confirm.env"
        settings.write_text(settings.read_text() + "export AUDIT_DATA_STOP_FREE_GIB=1\n")
        self.refused(["fit", "b"], "tracked files differ from HEAD")
        f.git("checkout", "-q", "--", ".")
        (f.x/"notes.txt").write_text("a later commit\n")
        f.git("add", "-A")
        f.git("commit", "-qm", "later")
        self.refused(["fit", "b"], "is not the frozen execution revision")          # wrong HEAD
        f.git("reset", "-q", "--hard", f.exec)
        place = f.s/"audit-launch/place_audit.py"
        place.write_text(place.read_text() + "\n# drift\n")
        self.refused(["fit", "b"], "an operator tool differs")
        place.write_text(STUB_PLACE)
        manifest = f.x/"ops/cpu-confirm-tools.sha256"
        manifest.write_text("".join(l + "\n" for l in manifest.read_text().splitlines()[1:]))
        f.git("commit", "-qam", "drop a pin")
        record = json.loads((f.r/"protocol-freeze.json").read_text())
        record["record"]["chains"]["cpu"]["revision"] = f.git("rev-parse", "HEAD")
        (f.r/"protocol-freeze.json").write_text(json.dumps(record))
        self.refused(["fit", "b"], "does not list exactly the pinned tools")
        self.assertEqual(f.stages(), [])
        logs = sorted((f.s/"cpu-confirm/logs").iterdir())
        self.assertTrue(logs)
        for log in logs:                                       # every invocation kept, with its exit status
            self.assertRegex(log.read_text().splitlines()[-1], r"^# exit \d+ at ")

    def test_fit_refusals_before_claim_then_seal(self):
        f = self.f
        self.refused(["fit", "b"], "not ready for its fit stage")    # no audit yet
        audit = f.r/"cpu/extraction-audit-b"
        audit.mkdir(parents=True)
        (audit/"passed.json").write_text("{}")
        (audit/"linked").write_text("x")
        out = self.refused(["fit", "b"], "REFUSED before any claim", STUB_STAGE="refuse")
        self.assertIn("rerun without --retry", out)
        self.assertFalse((f.r/"staged/stages.log").exists())
        self.refused(["fit", "b"], "placement check failed", STUB_PLACEMENT="refuse")
        self.refused(["fit", "b"], "check-limits.sh check failed", STUB_LIMITS="3")
        self.assertEqual(len(f.stages()), 1)
        rc, out = f.run("fit", "b")
        self.assertEqual(rc, 0, out)
        self.assertIn("sealed fit b", out)
        limits = [l for l in f.called() if l.startswith("limits ")][-1]
        self.assertIn("DATA_MIN_FREE_GB=60", limits)                  # 55 GiB stop + 5 GiB headroom
        self.assertIn("ROOT_MAX_USED_PCT=70;", limits)               # the explicit 70% admission ceiling (stop 75%)
        watched = [l for l in f.called() if l.startswith("place_audit --watch b-fit -- python3 -B cpu_protocol.py stage fit b")]
        self.assertEqual(len(watched), 2)                             # the refused attempt and this one
        rc, out = f.run("fit", "b")
        self.assertEqual(rc, 0, out)
        self.assertIn("already sealed", out)
        self.assertEqual(len(f.stages()), 2)                          # not run again

    def test_open_passes_the_review_to_cpu_protocol(self):
        f = self.f
        for cell in "bc":
            audit = f.r/f"cpu/extraction-audit-{cell}"
            audit.mkdir(parents=True)
            (audit/"passed.json").write_text("{}")
            (audit/"linked").write_text("x")
        evid, rev = f.evidence()
        self.refused(["open", evid], "seal b and c and reduce the fit")
        f.seal_development()
        _, held = f.evidence(review=dict(decision="HOLD"))
        self.refused(["open", evid, held], "open-campaign refused the evidence")
        self.refused(["open", "no-such-ref"], "is not a commit")
        self.refused(["open", f.exec], "must hold exactly one freeze packet")
        self.assertFalse((f.r/"staged/campaign.json").exists())
        _, good = f.evidence()
        rc, out = f.run("open", evid)                                 # REVIEW defaults to the evidence branch tip
        self.assertEqual(rc, 0, out)
        campaign = json.loads((f.r/"staged/campaign.json").read_text())
        self.assertEqual((campaign["evidence_commit"], campaign["review_commit"]), (evid, good))
        packet = f.s/"cpu-confirm/campaign-packet"
        self.assertEqual(sorted(p.name for p in packet.iterdir()), ["campaign.json", "campaign.json.sha256", "staged-digests.json"])
        self.assertEqual((packet/"campaign.json").read_bytes(), (f.r/"staged/campaign.json").read_bytes())
        rc, out = f.run("open", evid, good)
        self.assertEqual(rc, 0, out)
        self.assertIn("already open", out)
        self.refused(["open", evid, rev], "another evidence or review commit")

    def opened(self):
        f = self.f
        for cell in "bc":
            audit = f.r/f"cpu/extraction-audit-{cell}"
            audit.mkdir(parents=True)
            (audit/"passed.json").write_text("{}")
            (audit/"linked").write_text("x")
        f.seal_development()
        evid, rev = f.evidence()
        rc, out = f.run("open", evid, rev)
        self.assertEqual(rc, 0, out)
        return f.commit_campaign()

    def test_prepare_refusals_then_phases_in_order(self):
        f = self.f
        ce = self.opened()
        campaign = f.r/"staged/campaign.json"
        original = campaign.read_bytes()
        campaign.write_bytes(original + b"\n")                       # a replaced campaign
        self.refused(["prepare", "d", ce], "the live campaign.json differs from the committed campaign")
        campaign.write_bytes(original)
        inventory = f.s/"inventory/d-parquet.tsv"
        listing = inventory.read_text()
        inventory.write_text(listing + "d\tinstance_usage\ty.parquet.gz\tBBBB\t1\n")     # a changed inventory
        self.refused(["prepare", "d", ce], "differs from the campaign's source listing")
        inventory.write_text(listing)
        self.refused(["prepare", "e", ce], "not ready for preparation")   # d first
        self.refused(["prepare", "d", ce], "the download gate refused", STUB_GATE="3")
        self.assertEqual([l for l in f.called() if l.startswith("fetch_usage")], [])
        self.refused(["prepare", "d", ce], "did not complete", STUB_WATCH_STOP="d-usage")
        self.refused(["prepare", "d", ce], "did not complete", STUB_FETCH="fail")
        before = len(f.called())
        rc, out = f.run("prepare", "d", ce)
        self.assertEqual(rc, 0, out)
        steps = [l.split()[0] if not l.startswith("place_audit") else " ".join(l.split()[:2])
                 for l in f.called()[before:]]
        order = [s for s in steps if s in ("check-limits", "phase-gate", "place_audit --watch", "fetch_usage",
                                           "verify_provenance", "place_audit d")]
        self.assertEqual(order, ["check-limits", "phase-gate", "place_audit --watch", "fetch_usage",
                                 "verify_provenance", "check-limits", "place_audit d"])
        gate = [l for l in f.called() if l.startswith("phase-gate d-usage")][-1]
        self.assertIn("d-usage 7 2 ", gate)                          # 1000 candidates x 6.3 MiB, rounded up
        self.assertIn("DATA_MIN_FREE_GB=60;", gate)
        self.assertIn("ROOT_MAX_USED_PCT=70;", gate)
        fetched = [l for l in f.called() if l.startswith("fetch_usage")][-1].split()
        handoff = f.s/"cpu-confirm/handoff/d"
        self.assertEqual(fetched[1:], ["d", str(handoff/"candidates.parquet"), str(handoff/"inventory.tsv")])
        self.assertEqual(oct(handoff.stat().st_mode & 0o777), "0o700")
        # one raw log per download attempt, never truncated: the stopped, the failed and the completed one
        attempts = sorted(f.s.glob("usage-d.attempt-*.log"))
        self.assertEqual(len(attempts), 3)
        self.assertEqual([a.read_text().splitlines()[-1:] for a in attempts if a.read_text()], [["done instance_usage d"]])
        self.assertIn("done instance_usage d", (f.s/"usage-d.log").read_text())
        rc, out = f.run("prepare", "d", ce)
        self.assertEqual(rc, 0, out)
        self.assertIn("re-entering place_audit.py", out)
        self.assertEqual(len(sorted(f.s.glob("usage-d.attempt-*.log"))), 3)   # nothing fetched again

    def test_prepare_recovers_an_audit_interrupted_after_publication(self):
        """passed.json is published but the launcher died before the snapshot link and record update: prepare
        re-enters place_audit.py (repair and revalidate), never downloads again, then removes only the unused reader."""
        f = self.f
        ce = self.opened()
        audit = f.r/"cpu/extraction-audit-d"
        audit.mkdir(parents=True)
        (audit/"passed.json").write_text('{"cell": "d"}\n')            # published, link missing
        (f.s/"audit-launch/d.attempt.json").write_text("{}")
        reader = f.loop/"d"/"attempt-7"/"reader"
        reader.mkdir(parents=True)
        (reader/"reconcile.db").write_bytes(b"x" * 10)
        self.refused(["evaluate", "d", ce], "not ready for evaluation")      # the crash window: the audit fails
        # Unauthorized evidence never reaches the launcher (codex review7 item 1): a commit without the campaign, an
        # unrelated valid commit, a campaign commit that differs from the live campaign, and a cell out of order.
        unrelated = f.git("commit-tree", f.git("rev-parse", f"{f.exec}^{{tree}}"), "-p", f.exec, "-m", "unrelated")
        campaign = f.r/"staged/campaign.json"
        original = campaign.read_bytes()
        campaign.write_bytes(original + b" ")
        self.refused(["prepare", "d", ce], "not ready for preparation", STUB_READER=str(reader))
        campaign.write_bytes(original)
        for bad in (f.evid, unrelated, f.exec):
            self.refused(["prepare", "d", bad], "not ready for preparation", STUB_READER=str(reader))
        e_audit = f.r/"cpu/extraction-audit-e"
        e_audit.mkdir(parents=True)
        (e_audit/"passed.json").write_text('{"cell": "e"}\n')
        self.refused(["prepare", "e", ce], "not ready for preparation")          # d is not sealed yet
        launched = [l for l in f.called() if l.startswith(("place_audit d ", "place_audit e ", "place_audit --reader"))]
        self.assertEqual(launched, [])
        self.assertFalse((audit/"linked").exists() or (e_audit/"linked").exists())
        self.assertTrue(reader.is_dir())
        outside = f.base/"elsewhere"/"reader"
        outside.mkdir(parents=True)
        self.refused(["prepare", "d", ce], "is not an attempt reader", STUB_READER=str(outside))
        self.assertTrue((audit/"linked").exists())                          # repaired before the reader check
        linked = f.loop/"d"/"attempt-8"
        linked.parent.mkdir(parents=True, exist_ok=True)
        linked.symlink_to(f.base/"elsewhere")
        self.refused(["prepare", "d", ce], "symlinked ancestor", STUB_READER=str(linked/"reader"))
        self.assertTrue(outside.is_dir())
        rc, out = f.run("prepare", "d", ce, STUB_READER=str(reader))
        self.assertEqual(rc, 0, out)
        self.assertIn("re-entering place_audit.py", out)
        self.assertEqual([l for l in f.called() if l.startswith("fetch_usage")], [])
        self.assertTrue([l for l in f.called() if l == f"place_audit d {f.s/'usage-d.log'}"])
        self.assertFalse(reader.exists())
        self.assertTrue(outside.is_dir())
        logged = (f.s/"deletions.log").read_text().splitlines()
        self.assertEqual(len(logged), 1)
        self.assertIn(f" 10 {reader} cpu-confirm: unused audit reader of d", logged[0])
        rc, out = f.run("evaluate", "d", ce)
        self.assertEqual(rc, 0, out)

    def test_evaluate_interruption_retry_crash_after_publication_and_finalize(self):
        f = self.f
        ce = self.opened()
        audit = f.r/"cpu/extraction-audit-d"
        audit.mkdir(parents=True)
        (audit/"passed.json").write_text("{}")
        (audit/"linked").write_text("x")
        self.refused(["evaluate", "e", ce], "not ready for evaluation")      # out of order
        self.refused(["evaluate", "d", f.evid], "not ready for evaluation")  # not a campaign evidence commit
        fits = len(f.stages())
        self.refused(["evaluate", "d", ce], "REFUSED before any claim", STUB_WATCH_STOP="d-evaluate")
        out = self.refused(["evaluate", "d", ce], "FAILED after claim", STUB_STAGE="fail-after-claim")
        self.assertIn("No automatic retry", out)
        self.assertEqual(len(f.stages()), fits + 1)                   # one attempt, never repeated by the wrapper
        self.assertTrue((f.r/"staged/d/failed-1/opened").exists())
        self.refused(["evaluate", "d", ce], "REFUSED before any claim")       # a second attempt needs --retry
        self.assertEqual(f.run("evaluate", "d", ce, "--retry", " ")[0], 2)    # an empty reason is a usage error
        rc, out = f.run("evaluate", "d", ce, "--retry", "INC-1: worker host lost", STUB_STAGE="crash-after-publish")
        self.assertEqual(rc, 0, out)
        self.assertIn("after publishing a valid part", out)
        stage = f.stages()[-1]
        self.assertIn(f"--campaign-evidence {ce}", stage)
        self.assertIn("--retry INC-1: worker host lost", stage)
        rc, out = f.run("evaluate", "d", ce)
        self.assertEqual(rc, 0, out)
        self.assertIn("already sealed", out)
        self.refused(["finalize", ce], "e has no sealed part")
        for cell in "efgh":
            audit = f.r/f"cpu/extraction-audit-{cell}"
            audit.mkdir(parents=True)
            (audit/"passed.json").write_text("{}")
            (audit/"linked").write_text("x")
            if cell == "e":
                n = len(f.stages())
                campaign = f.r/"staged/campaign.json"
                original = campaign.read_bytes()
                campaign.write_bytes(original + b" ")               # replaced after d was scored
                self.refused(["evaluate", "e", ce], "not ready for evaluation")
                self.assertEqual(len(f.stages()), n)
                campaign.write_bytes(original)
            rc, out = f.run("evaluate", cell, ce)
            self.assertEqual(rc, 0, out)
        rc, out = f.run("finalize", ce)
        self.assertEqual(rc, 0, out)
        self.assertIn(f"place_audit --watch finalize -- python3 -B cpu_protocol.py finalize --campaign-evidence {ce}",
                      f.called())
        rc, out = f.run("finalize", ce)
        self.assertEqual(rc, 0, out)
        self.assertIn("already finalized", out)
        self.assertIn(f"cpu_protocol verify-final --campaign-evidence {ce}", f.called())

    def test_finalize_accepts_only_a_verified_result(self):
        """One verifier (verify-final) for an existing result and a just-finalized one (codex review7 item 1)."""
        f = self.f
        ce = self.opened()
        for cell in "defgh":
            audit = f.r/f"cpu/extraction-audit-{cell}"
            audit.mkdir(parents=True)
            (audit/"passed.json").write_text("{}")
            (audit/"linked").write_text("x")
            rc, out = f.run("evaluate", cell, ce)
            self.assertEqual(rc, 0, out)
        finalized = lambda: [l for l in f.called() if l.startswith("cpu_protocol finalize")]
        out_dir = f.r/"confirmation"
        out_dir.mkdir()                                              # an empty output directory
        self.refused(["finalize", ce], "is not a complete final result")
        self.assertEqual(finalized(), [])
        out_dir.rmdir()
        self.refused(["finalize", ce], "left no result that verifies", STUB_FINAL="bad")   # published, wrong seal
        self.assertEqual(len(finalized()), 1)
        shutil.rmtree(out_dir)
        rc, out = f.run("finalize", ce, STUB_FINAL="crash-after-publish")   # killed after a valid publication
        self.assertEqual(rc, 0, out)
        self.assertIn("after publishing a result that verifies", out)
        rc, out = f.run("finalize", ce)
        self.assertEqual(rc, 0, out)
        self.assertIn("already finalized", out)
        self.assertEqual(len(finalized()), 2)                        # never recomputed
        # A valid result paired with the wrong campaign commit: another commit holding the same campaign files, and
        # the freeze evidence commit.
        wt = f.base/"evidence"
        f.git("commit", "-q", "--allow-empty", "-m", "another campaign commit", cwd=wt)
        other = f.git("rev-parse", "HEAD", cwd=wt)
        self.refused(["finalize", other], "is not a complete final result")
        self.refused(["finalize", f.evid], "is not a complete final result")
        report = out_dir/"cpu/report.md"
        report.write_text("edited\n")                                # a changed file under the seal
        self.refused(["finalize", ce], "is not a complete final result")
        self.assertEqual(len(finalized()), 2)


if __name__ == "__main__":
    unittest.main()
