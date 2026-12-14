"""Exercise production entry points in a disposable synthetic project."""
import base64
import hashlib
import csv
import json
import math
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from precision import dispersion, projection
from test_duckdb_funnel import CLI, EXPERIMENT
from trace import time_at


class PrecisionTest(unittest.TestCase):
    def test_paired_ratio_influence_and_equal_cell_weights(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root/"ledger"
            with ledger.open("w") as f:
                for ident, r in enumerate((1, 3)):
                    p = dict(r=r, count=2, hits=1, v=1.13, time=1, changes=2)
                    e = dict(p, r=1, v=1.243, changes=ident*2)
                    print(json.dumps(dict(cell="a", id=ident, audit=dict(prior_exposure=ident+1),
                                          issue=time_at(3), disposition="closed",
                                          issued_scores=dict(E=e,P=p))),file=f)
            pilot = dispersion(ledger)
            self.assertEqual(pilot["endpoints"]["Volume (E − 1.10 P) / observed time"]["point"],0)
            cap = pilot["endpoints"]["Capacity reduction"]
            self.assertAlmostEqual(pilot["endpoints"]["Additional changes"]["sd"], math.sqrt(2))
            self.assertIsNone(pilot["trimmed_endpoints"]["Capacity reduction"]["sd"])
            self.assertAlmostEqual(cap["point"], .5)
            self.assertAlmostEqual(cap["sd"], math.sqrt(2)/4)
            for i,c in enumerate("defgh",1):
                (root/c).mkdir()
                (root/c/"funnel.csv").write_text(f"cell,stage,count\n{c},proxy_eligible_days7_28,{10*i}\n")
            text = projection(pilot,root)
            from statistics import NormalDist
            z = NormalDist().inv_cdf
            mde = (z(.975)+z(.8))*cap["sd"]*math.sqrt(sum(1/(10*i) for i in range(1,6)))/5
            self.assertIn(f"{100*mde:.5g} pp",text)
            self.assertTrue(text.startswith("# LEGACY: projected day-28 precision for grid E versus P"))

    def test_primary_projection_is_e_class_versus_autopilot_on_the_amended_cohort(self):
        import amended_eval
        import stats
        from precision import primary_dispersion, primary_projection
        from statistics import NormalDist
        def s(r, hits=0, v=0.0, changes=0):
            return dict(r=r, hits=hits, count=10, v=v, time=10, changes=changes, cost=0, excess95=0)
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp)/"ledger"
            rows = []
            for ident, (e, a) in enumerate([(9, 10), (8, 10), (12, 10), (5, 6), (7, 7)]):
                scores = dict(E=s(1), P=s(1), **{"E-class": s(e, hits=ident % 2, v=.01*ident, changes=ident % 3),
                                                 "Autopilot-style": s(a, v=.01)})
                rows.append(dict(resource="cpu", cell="a", id=ident, issue=time_at(3), disposition="closed",
                                 audit=dict(prior_exposure=ident), issued_scores=scores))
            rows.append(dict(rows[0], id=90, disposition="attrition", issued_scores={}))    # not in the cohort
            rows.append(dict(rows[0], id=91, issue=time_at(2)))                             # other issue week
            ledger.write_text("".join(json.dumps(r)+"\n" for r in rows))
            pilot = primary_dispersion(ledger)
            self.assertEqual((pilot["contrast"], pilot["collections"], pilot["trimmed_collections"]),
                             ("cpu/E-class-Autopilot-style", 5, 4))
            self.assertEqual((pilot["min_reduction"], pilot["harm_limits"]), ("1/10", [.01, 0, 1]))
            # Each point is stats.compare's for the primary contrast on amended_eval's cohort.
            data = amended_eval.load(ledger, "cpu")
            compared = stats.compare(data, "Autopilot-style", 20, method="E-class")["point"]
            names = list(pilot["endpoints"])
            for name, expected in zip(names, compared):
                self.assertAlmostEqual(pilot["endpoints"][name]["point"], float(expected))
            terms = [(10-9, 10), (10-8, 10), (10-12, 10), (6-5, 6), (0, 7)]
            point = sum(x for x, _ in terms)/sum(y for _, y in terms)
            denom = sum(y for _, y in terms)/5
            from statistics import stdev
            sd = stdev((x-point*y)/denom for x, y in terms)
            self.assertAlmostEqual(pilot["endpoints"]["Capacity reduction"]["sd"], sd)
            pilot = json.loads(json.dumps(pilot, default=float))
            sizes = dict(d=100, e=200, f=300, g=400, h=500)
            text = primary_projection(pilot, sizes)
            z = NormalDist().inv_cdf
            se = sd*math.sqrt(sum(1/n for n in sizes.values()))/5
            mde = max(.1, z(.975)*se)+z(.8)*se
            self.assertIn(f"true reduction ≥ {100*mde:.5g} pp", text)
            self.assertIn(f"| {100*se:.5g} pp |", text)
            self.assertIn("point ≥ 10% and 95% lower end > 0", text)
            self.assertIn("one-sided 95% upper bound ≤ 1 pp", text)
            self.assertTrue(text.startswith("# Projected day-28 power for the confirmatory contrast: "
                                            "cpu/E-class-Autopilot-style"))
            power = NormalDist().cdf((point-max(.1, z(.975)*se))/se)
            self.assertIn(f"| {power:.3f} |", text)
            # The shared shock is an assumed stress scenario; its capacity-only threshold is labelled as such.
            shock = sd*math.hypot(math.sqrt(sum(1/n for n in sizes.values()))/5, .1)
            self.assertIn("| Top decile by prior exposure removed | Shared shock (assumed 10% multiplier) |", text)
            self.assertIn("Capacity-only 80% power threshold under the assumed shared shock (10% multiplier, "
                          f"not estimated): true reduction ≥ {100*(max(.1, z(.975)*shock)+z(.8)*shock):.5g} pp.", text)
            self.assertIn("not a conservative bound", text)
            # With positive capacity SE the capacity marginal at its own 80% threshold is 0.8.
            self.assertIn("80% power threshold, with pilot-like harms: between ", text)
            rows[1] = dict(rows[1], cell="b")
            ledger.write_text("".join(json.dumps(r)+"\n" for r in rows))
            with self.assertRaisesRegex(ValueError, "isolated pilot"):
                primary_dispersion(ledger)

    def test_joint_at_threshold_uses_the_actual_capacity_marginal(self):
        """Constant capacity (zero SE): the point equals the truth, so passing at the threshold is certain, not 0.8."""
        from precision import primary_dispersion, primary_projection
        def s(r):
            return dict(r=r, hits=0, count=10, v=0.0, time=10, changes=0, cost=0, excess95=0)
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp)/"ledger"
            rows = [dict(resource="cpu", cell="a", id=ident, issue=time_at(3), disposition="closed",
                         audit=dict(prior_exposure=ident),
                         issued_scores=dict(E=s(1), P=s(1), **{"E-class": s(4*r), "Autopilot-style": s(5*r)}))
                    for ident, r in enumerate((1, 2, 3, 4, 5))]
            ledger.write_text("".join(json.dumps(r)+"\n" for r in rows))
            pilot = json.loads(json.dumps(primary_dispersion(ledger), default=float))
            cap = pilot["endpoints"]["Capacity reduction"]
            self.assertAlmostEqual(cap["point"], .2)
            self.assertEqual(cap["sd"], 0)
            text = primary_projection(pilot, dict(d=100, e=200, f=300, g=400, h=500))
            self.assertIn("true reduction ≥ 10 pp", text)
            self.assertIn("At a true reduction equal to the 80% power threshold, with pilot-like harms: "
                          "between 1.000 and 1.000 (Fréchet bounds; 1.000 if the endpoints were independent).", text)
            self.assertNotIn("0.800", text)


@unittest.skipUnless(shutil.which(CLI), "local DuckDB CLI required")
class ProtocolTest(unittest.TestCase):
    def test_workflow(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)/"project"
            exp = root/"experiments"/EXPERIMENT.name
            shutil.copytree(EXPERIMENT,exp,ignore=shutil.ignore_patterns("results","__pycache__"))
            plan = Path("research/design/paper-algorithm-plan.md")
            (root/plan.parent).mkdir(parents=True)
            shutil.copy(EXPERIMENT.parents[1]/plan,root/plan)
            shutil.copy(EXPERIMENT.parents[1]/plan.with_name("memory-extension.md"),root/plan.parent)
            shutil.copy(EXPERIMENT.parents[1]/plan.with_name("amendment-autopilot-primary.md"),root/plan.parent)
            results = exp/"results"
            state = root/".state"
            state.mkdir()
            # 2026-12-13: the staged disk gate reads the host limits as check-limits.sh does; the synthetic project's
            # own limits file (its temporary directory as the data path) keeps the workflow independent of this host
            hosts = root/".agents/hosts"
            hosts.mkdir(parents=True)
            (hosts/f"{socket.gethostname().split('.')[0]}.env").write_text(
                f"DATA_PATH={root}\nDATA_MIN_FREE_GB=1\nDATA_MAX_USED_GB=1000000\nROOT_MAX_USED_PCT=80\n")
            data = root/"data/google-clusterdata-2019/v3"
            data.mkdir(parents=True)
            # 2026-12-14 (codex review6 item 3): the staged fixture commits freeze and campaign evidence. A private
            # repository borrows this one's objects (alternates) with HEAD at this checkout's commit, so the fixture's
            # commits and refs never enter the real repository.
            common = subprocess.check_output(["git","rev-parse","--path-format=absolute","--git-common-dir"],
                                             cwd=EXPERIMENT,text=True).strip()
            head = subprocess.check_output(["git","rev-parse","HEAD"],cwd=EXPERIMENT,text=True).strip()
            git = Path(tmp)/"git"
            subprocess.run(["git","init","-q","--bare",git],check=True)
            (git/"objects/info/alternates").write_text(f"{common}/objects\n")
            subprocess.run(["git","--git-dir",git,"update-ref","--no-deref","HEAD",head],check=True)
            env = dict(os.environ,DUCKDB=str(CLI),GIT_DIR=str(git),
                       GIT_WORK_TREE=subprocess.check_output(["git","rev-parse","--show-toplevel"],
                                                            cwd=EXPERIMENT,text=True).strip())
            def cmd(*args, error=None, resource="cpu"):
                result = subprocess.run([sys.executable,"-B","protocol.py",*args],cwd=exp,env=dict(env,ONE_REPORT_RESOURCE=resource),
                                        capture_output=True,text=True)
                if error:
                    self.assertNotEqual(result.returncode,0)
                    self.assertIn(error,result.stderr)
                else:
                    self.assertEqual(result.returncode,0,result.stderr)
                return result.stdout

            for script in ("fetch_usage.sh","usage_provenance.py","verify_provenance","fetch.sh","droplist.sh"):
                shutil.copy(EXPERIMENT.parents[1]/"data/google-clusterdata-2019/v3"/script,data/script)
            manifest = []
            listings = {}
            for cell in "abcdefgh":
                base = data/"processed"/cell
                funnel = results/"funnel-local"/cell
                funnel.mkdir(parents=True)
                (funnel/"candidate-exposure.csv").write_text("w,us\n"+"".join(f"{w},6300000000\n" for w in range(4)))
                (funnel/"funnel.csv").write_text(f"cell,stage,count\n{cell},proxy_eligible_days7_28,3\n")
                # Three sparse recurrent jobs, observed for five minutes each day.
                queries = {"collection_events": """SELECT i collection_id, 0 collection_type, 0 AS time,
                    'u' AS "user", i::VARCHAR collection_logical_name,0 parent_collection_id,
                    1 vertical_scaling,0 alloc_collection_id FROM range(1,4) t(i)""",
                    "instance_usage": """SELECT *, 0 instance_index, 0 collection_type, 0 alloc_collection_id,
                    1 machine_id, .25+i*.01 avg_cpu, 1 sample_rate, start_time+300000000 end_time
                    FROM starts""",
                    "instance_events": """SELECT collection_id,0 instance_index,0 collection_type,
                    0 alloc_collection_id, 1 machine_id, NULL::INT missing_type,.5 request_cpus,.4 request_memory,
                    start_time+k*300000000 AS time, CASE WHEN k=1 AND collection_id=1 THEN 5 ELSE 3+k END AS type FROM starts CROSS JOIN range(2) t(k)"""}
                sql = [f"COPY (SELECT i collection_id FROM range(1,4) t(i)) TO '{funnel}/candidates.parquet'",
                       """CREATE TABLE starts AS SELECT i,i collection_id,600000000+d*86400000000 start_time
                          FROM range(1,4) t(i), range(29) u(d)"""]
                for table,query in queries.items():
                    (base/table).mkdir(parents=True)
                    sql.append(f"COPY ({query}) TO '{base}/{table}/s.parquet'")
                    count = {"collection_events":3,"instance_events":174,"instance_usage":87}[table]
                    manifest.append([cell,table,"s.parquet.gz","fixture",1,count])
                subprocess.run([CLI,"-batch","-bail"],input=";\n".join(sql)+";",text=True,
                               check=True,cwd=root,stdout=subprocess.DEVNULL)
                raw = base/"s.parquet.gz"
                projected = base/"instance_usage/s.parquet"
                subprocess.run([CLI,"-c",f"""COPY (SELECT * EXCLUDE(avg_cpu),
                    0 alloc_instance_index,{{'cpus':avg_cpu,'memory':avg_cpu/2}} average_usage,
                    {{'cpus':avg_cpu,'memory':avg_cpu*2}} maximum_usage,
                    {{'cpus':avg_cpu,'memory':NULL::DOUBLE}} random_sample_usage,
                    CASE WHEN collection_id=2 THEN 1 ELSE avg_cpu END assigned_memory,
                    CASE WHEN start_time=600000000+28*86400000000 THEN NULL ELSE .05 END page_cache_memory FROM '{projected}'
                    UNION ALL BY NAME SELECT 8 collection_id,0 collection_type,0 alloc_collection_id,
                       1815000000000::BIGINT start_time,1815300000000::BIGINT end_time,
                       {{'cpus':9.0,'memory':1.0}} average_usage) TO '{raw}' (FORMAT parquet)"""],check=True)
                projected.unlink()
                listing = [r[:5] for r in manifest if r[0]==cell and r[1]!="instance_usage"]
                md5 = base64.b64encode(hashlib.md5(raw.read_bytes()).digest()).decode()
                listing.append([cell,"instance_usage",raw.name,md5,raw.stat().st_size])
                listings[cell] = base/"expected.tsv"
                with listings[cell].open("w") as stream:
                    csv.writer(stream,delimiter="\t").writerows(listing)
            manifest = [r for r in manifest if r[1]!="instance_usage"]
            with (data/"manifest.tsv").open("w") as f:
                csv.writer(f,delimiter="\t").writerows(manifest)
            for cell,path in listings.items():
                folder = results/"funnel-local"/cell
                for resource in ("cpu","memory"):
                    (folder/resource).mkdir()
                    for name in ("funnel.csv","candidate-exposure.csv","candidates.parquet"):
                        shutil.copy(folder/name,folder/resource/name)
                subprocess.run([sys.executable,"-B","-c",
                    "import json,sys;from sql.duckdb.run import candidate_binding,EXPERIMENT;"
                    "c=sys.argv[1];p=EXPERIMENT/'results/funnel-local'/c/'candidates.parquet';"
                    "p.with_name('candidate-binding.json').write_text(json.dumps(candidate_binding(c,p)))",cell],
                    cwd=exp,env=env,check=True)
                subprocess.run([data/"fetch_usage.sh",cell,results/"funnel-local"/cell/"candidates.parquet",
                                path,"--bucket",path.parent],check=True,env=env)
            log = state/"gcd2019-usage.log"
            log.write_text("done instance_usage b\n")
            cmd("full-audit","a",error="no instance_usage completion")
            cmd("pilot","a",error="passed.json")
            cmd("pilot","d",error="invalid choice")
            cmd("freeze","--manifest","tagged.json","--input","tagged.rows",error="audited local")
            cmd("freeze",error="pilot-input.json")
            cmd("confirm",error="requires a protocol freeze")
            log.write_text("done instance_usage a b c d e f g h\n")
            sql_path = exp/"sql/duckdb/extraction_audit.sql"
            original = sql_path.read_text()
            # Introduce actual join duplication and an understated coverage denominator.
            sql_path.write_text(original.replace("-- Every source window",
                "INSERT INTO checked SELECT * FROM checked;\n-- Every source window"))
            cmd("full-audit","a",error="unexplained many-to-many")
            self.assertFalse((results/"cpu"/"extraction-audit-a").exists())
            sql_path.write_text(original.replace(" AS proxy_us", "*0 AS proxy_us"))
            cmd("full-audit","a",error="coverage exceeds 100%")
            sql_path.write_text(original)
            # A done marker with missing projection or missing receipt cannot certify the cell.
            event = data/"processed/a/instance_events/s.parquet"
            event.rename(event.with_suffix(".part"))
            cmd("full-audit","a",error="candidate funnel provenance differs")
            event.with_suffix(".part").rename(event)
            original_event = event.read_bytes()
            event.write_bytes(original_event+b"same manifest")
            cmd("full-audit","a",error="candidate funnel provenance differs")
            event.write_bytes(original_event)
            ledger = data/"manifest.tsv"
            before = ledger.read_bytes()
            ledger.write_bytes(b"".join(line for line in before.splitlines(keepends=True)
                                        if not line.startswith(b"a\tinstance_events\t")))
            cmd("full-audit","a",error="candidate funnel provenance differs")
            ledger.write_bytes(before)
            preprocessor = data/"droplist.sh"
            original_script = preprocessor.read_bytes()
            preprocessor.write_bytes(original_script+b"\n")
            cmd("full-audit","a",error="candidate funnel provenance differs")
            preprocessor.write_bytes(original_script)
            for cell in "abcdefgh":
                cmd("full-audit",cell)
            with (results/"cpu"/"extraction-audit-a/proxy-check.csv").open() as f:
                self.assertEqual([row["difference_us"] for row in csv.DictReader(f)],["0"]*4)
            snapshots = [state/json.loads((results/"cpu"/f"extraction-audit-{c}/passed.json").read_text())["snapshot"]
                         for c in "bcdefgh"]
            subprocess.run([sys.executable,"-B","run.py","--phase","confirm","--diagnostics-only",
                            "--local-extraction",*snapshots,"--out",state/"diag"],cwd=exp,env=env,check=True)
            self.assertEqual([p.name for p in (state/"diag").iterdir()],["diagnostics.json"])
            diag = json.loads((state/"diag/diagnostics.json").read_text())["d"]
            self.assertLess(diag["paired_cpu_share"],diag["candidate_paired_cpu_share"])
            self.assertAlmostEqual(diag["raw_population_cpu_hours"]-diag["total_cpu_hours"],9/12)
            audit = results/"cpu"/"extraction-audit-a"
            snapshot = state/json.loads((audit/"passed.json").read_text())["snapshot"]
            (snapshot/"usage/extra.parquet").touch()
            cmd("pilot",error="audit hashes differ")
            (snapshot/"usage/extra.parquet").unlink()
            reader = exp/"trace.py"
            original_reader = reader.read_bytes()
            reader.write_bytes(original_reader+b"\n")
            cmd("pilot",error="audit hashes differ")
            reader.write_bytes(original_reader)
            cmd("pilot")
            pilot = results/"cpu"/"pilot-a"
            pilot_diag = json.loads((pilot/"diagnostics.json").read_text())["a"]
            self.assertAlmostEqual(pilot_diag["raw_population_cpu_hours"], pilot_diag["total_cpu_hours"])
            self.assertEqual(cmd("precision"),(pilot/"precision.md").read_text())
            self.assertEqual(json.loads((pilot/"dispersion.json").read_text())["collections"],2)
            for path in (exp/"policies.py",pilot/"ledger.ndjson",pilot/"issues.ndjson",
                         exp/"sql/duckdb/extraction_audit.sql"):
                before = path.read_bytes()
                path.write_bytes(before+b"\n")
                cmd("freeze",error="pilot inputs")
                path.write_bytes(before)
            cmd("freeze",error="pilot-input.json")
            for cell in "abcdefgh":
                cmd("full-audit",cell,resource="memory")
            mem_audit = results/"memory/extraction-audit-a/passed.json"
            original_pass = mem_audit.read_bytes()
            shutil.copy(audit/"passed.json",mem_audit)
            cmd("pilot",resource="memory",error="replays cpu, not memory")
            mem_audit.write_bytes(original_pass)
            config = root/"configs.json"
            config.write_text('[{"joint":true,"cpu":{"second":[24]},"memory":{"observation":"without_cache","memory_block_hours":24}}]')
            mem_snapshot = state/json.loads(original_pass)["snapshot"]
            subprocess.run([sys.executable,"-B","run.py","--configs",config,"--local-extraction",snapshot,
                            "--memory-extraction",mem_snapshot,"--out",state/"joint","--split","odd","--draws","2"],
                           cwd=exp,env=env,check=True)
            tuned = json.loads((state/"joint/tuning.json").read_text())["summaries"][0]
            self.assertEqual(tuned["complete_case"]["matched"],2)
            self.assertLess(tuned["complete_case"]["without_cache"]["E"],tuned["complete_case"]["complete_peak"]["E"])
            self.assertEqual(tuned["oom_proxy"]["a"]["high"]["events"],29)
            cmd("pilot",resource="memory")
            mem_diag = json.loads((results/"memory/pilot-a/diagnostics.json").read_text())["a"]
            self.assertAlmostEqual(mem_diag["raw_population_peak_memory_hours"],
                                   2*pilot_diag["raw_population_cpu_hours"])
            self.assertAlmostEqual(mem_diag["paired_peak_memory_share"],pilot_diag["paired_cpu_share"])
            self.assertIn("0.2 pp",(results/"memory/pilot-a/precision.md").read_text())
            memory_input = results/"memory/pilot-a/pilot-input.json"
            saved_input = memory_input.read_bytes()
            shutil.copy(pilot/"pilot-input.json",memory_input)
            cmd("freeze",error="pilot resource")
            memory_input.write_bytes(saved_input)
            stale = results/"funnel-local/d/memory/funnel.csv"
            original = stale.read_text()
            stale.write_text(original.replace(",3",",4"))
            cmd("freeze",error="planning funnel")
            stale.write_text(original)
            self.cpu_scope(root, exp, results, env, cmd)
            cmd("freeze",error="maintainer-approved")
            approved = hashlib.sha256((root/plan.with_name("memory-extension.md")).read_bytes()).hexdigest()
            cmd("freeze","--approved-design-sha256",approved)
            record = (results/"protocol-freeze.json").read_bytes()
            cmd("freeze",error="FileExistsError")
            self.assertEqual(record,(results/"protocol-freeze.json").read_bytes())
            for path,marker in [(root/plan, "pilot inputs"), (exp/"sql/duckdb/clock.sql", "pilot inputs"),
                                (data/"manifest.tsv","manifest prefix")]:
                before = path.read_bytes()
                path.write_bytes(before.replace(b"fixture", b"changed", 1) if path.suffix==".tsv"
                                 else before+b"\n")
                cmd("confirm",error=marker)
                self.assertFalse((results/"confirmation").exists())
                path.write_bytes(before)
            (results/"protocol-freeze.json").write_bytes(record.replace(b'"dirty":', b'"altered":'))
            cmd("confirm",error="record hash differs")
            (results/"protocol-freeze.json").write_bytes(record)
            with (data/"manifest.tsv").open("a") as f:
                f.write("h\tmachine_events\tnew-shard.gz\tfixture\t1\t1\n")
            cmd("confirm")
            summary = json.loads((results/"confirmation/cpu/summary.json").read_text())
            joint = json.loads((results/"confirmation/decisions.json").read_text())
            self.assertEqual([s for _,s in joint["sequence"]][1:],["not_reached"]*5)
            comparisons = summary["comparisons"]
            self.assertFalse(comparisons["P"]["pass_gates"])
            self.assertEqual(comparisons["refresh"]["gate_status"],"awaiting_joint_sequence")
            self.assertIn("realized fits, controls, cells (five in confirmation), and week",
                          (results/"confirmation/cpu/report.md").read_text())
            self.assertEqual(summary["development"],dict(b=3,c=3))
            self.assertEqual(set(summary["comparisons"]["P"]["totals"]),set("defgh"))
            # Seal and restore outside the live data tree. Remove every fixture
            # input, audit and snapshot before exercising the restored protocol.
            def bundle(action,cell,folder,*extra,ok=True):
                result = subprocess.run([sys.executable,"-B","cell_bundle.py",action,cell,folder,*extra],
                    cwd=exp,env=env,text=True,capture_output=True)
                self.assertEqual(result.returncode==0,ok,result.stderr)
                return result.stdout.strip()

            seals = {}
            for cell in "abcdefgh":
                folder = root/"sealed"/cell
                seals[cell] = bundle("seal",cell,folder)
                self.assertEqual(bundle("verify-live",cell,folder),seals[cell])
            source = root/"sealed/a"
            bundle("sensitivities","a",source,"--out",root/"before.json")
            live_usage = data/"processed/a/instance_usage/s.parquet"
            original_usage = live_usage.read_bytes()
            live_usage.write_bytes(original_usage+b"changed")
            bundle("verify-live","a",source,ok=False)
            self.assertEqual(bundle("verify","a",source),seals["a"])
            live_usage.write_bytes(original_usage)
            side = source/"receipts/s.json"
            before = side.read_bytes()
            side.write_bytes(before+b" ")
            bundle("verify","a",source,ok=False)
            side.write_bytes(before)
            shutil.rmtree(data/"processed")
            (data/"manifest.tsv").unlink()
            shutil.rmtree(state)
            results.rename(root/"live-results")
            for cell in "abcdefgh":
                folder = root/"restored"/cell
                self.assertEqual(bundle("restore",cell,root/"sealed"/cell,"--out",folder),seals[cell])
            shutil.rmtree(root/"sealed")
            env["ONE_REPORT_BUNDLES"] = str(root/"restored")
            # Revalidate the original freeze with its original pilot artifacts,
            # independently of rebuilding new pilots and a new freeze below.
            for resource in ("cpu","memory"):
                shutil.copytree(root/"live-results"/resource/"pilot-a",results/resource/"pilot-a")
            shutil.copy(root/"live-results/protocol-freeze.json",results/"protocol-freeze.json")
            subprocess.run([sys.executable,"-B","-c","import protocol; protocol.verify_freeze()"],
                           cwd=exp,env=env,check=True)
            shutil.rmtree(results)
            for resource in ("cpu","memory"):
                for cell in "abcdefgh":
                    cmd("full-audit",cell,resource=resource)
                cmd("pilot",resource=resource)
                self.assertEqual((results/resource/"pilot-a/ledger.ndjson").read_bytes(),
                                 (root/"live-results"/resource/"pilot-a/ledger.ndjson").read_bytes())
            cmd("freeze","--approved-design-sha256",approved)
            cmd("confirm")
            for resource in ("cpu","memory"):
                ledger_file = Path("confirmation")/resource/"ledger.ndjson"
                self.assertEqual((results/ledger_file).read_bytes(),(root/"live-results"/ledger_file).read_bytes())
            bundle("sensitivities","a",root/"restored/a","--out",root/"after.json")
            self.assertEqual((root/"before.json").read_bytes(),(root/"after.json").read_bytes())
            sensitivity = json.loads((root/"after.json").read_text())
            cache = sensitivity["cache"]
            self.assertEqual((cache["accepted_windows"],cache["missing_or_invalid_windows"],
                              cache["matched_job_weeks"]),(87,3,6))
            self.assertEqual(cache["coverage"]["peak"],cache["coverage"]["without_cache"])
            self.assertLess(cache["grid_totals"]["without_cache"]["(1.0, 1.0)"]["reservation"],
                            cache["grid_totals"]["peak"]["(1.0, 1.0)"]["reservation"])
            self.assertEqual(sensitivity["oom_proxy"]["high"],dict(events=29,eligible=58,excluded=0,fraction=.5))
            self.assertEqual(sensitivity["oom_proxy"]["below"],dict(events=0,eligible=29,excluded=0,fraction=0))
            with (exp/"policies.py").open("a") as f:
                f.write("\n# fixture drift\n")
            cmd("confirm",error="pilot inputs")

    def cpu_scope(self, root, exp, results, env, cmd):
        """CPU-only freeze and confirmation (memory deferred), then leave no trace for the legacy flow."""
        def cpu(*args, error=None, resource="cpu", **extra):
            result = subprocess.run([sys.executable,"-B","cpu_protocol.py",*map(str,args)],cwd=exp,
                                    env=dict(env,ONE_REPORT_RESOURCE=resource,**extra),capture_output=True,text=True)
            if error:
                self.assertNotEqual(result.returncode,0)
                self.assertIn(error,result.stderr)
            else:
                self.assertEqual(result.returncode,0,result.stderr)
            return result.stdout
        def sha(path):
            return hashlib.sha256(path.read_bytes()).hexdigest()
        amendment = root/"research/design/amendment-autopilot-primary.md"
        devrec = root/"research/development-record.md"
        devrec.write_text("2026-12-05 cell a inspected; E-class locked before b-c\n")
        freeze = results/"protocol-freeze.json"
        cpu("confirm",error="requires a protocol freeze")
        undated = root/"research/undated.md"
        for text in ("tried things\n", "on 2026-99-99 tried things\n"):
            undated.write_text(text)
            cpu("freeze","--approved-amendment-sha256",sha(amendment),"--development-record",undated,
                error="dated log")
        # The freeze binds the confirmatory contrast's planning projection, written once from the pilot ledger.
        cpu("freeze","--approved-amendment-sha256",sha(amendment),"--development-record",devrec,
            error="run cpu_protocol.py precision")
        cpu("precision",resource="memory",error="ONE_REPORT_RESOURCE=cpu")
        cpu("precision")
        primary = results/"cpu/pilot-a-primary"
        self.assertIn("cpu/E-class-Autopilot-style",(primary/"precision.md").read_text())
        self.assertEqual(json.loads((primary/"dispersion.json").read_text())["collections"],
                         json.loads((results/"cpu/pilot-a/dispersion.json").read_text())["collections"])
        self.assertTrue((results/"cpu/pilot-a/precision.md").read_text().startswith("# LEGACY"))
        cpu("precision",error="FileExistsError")
        cpu("freeze","--approved-amendment-sha256","0"*64,"--development-record",devrec,error="amendment SHA-256")
        cpu("freeze","--approved-amendment-sha256",sha(amendment),"--development-record",devrec,
            resource="memory",error="ONE_REPORT_RESOURCE=cpu")
        cpu("freeze","--approved-amendment-sha256",sha(amendment),"--development-record",devrec)
        record = freeze.read_bytes()
        self.assertEqual(json.loads(record)["record"]["scope"],"cpu")
        self.assertEqual(set(json.loads(record)["record"]["chains"]),{"cpu"})
        self.assertEqual(json.loads(record)["record"]["precision"]["contrast"],"cpu/E-class-Autopilot-style")
        # 2026-12-14 (codex freeze-runbook item 4): the freeze binds the five d-h source identities.
        identities = json.loads(record)["record"]["source_identity"]
        self.assertEqual(sorted(identities),list("defgh"))
        listing_d = root/"data/google-clusterdata-2019/v3/processed/d/source-inventory.tsv"
        self.assertEqual(identities["d"]["source_inventory"],sha(listing_d))
        # One freeze of either kind: the legacy freezer refuses, its verifier rejects the CPU record.
        approved = sha(root/"research/design/memory-extension.md")
        cmd("freeze","--approved-design-sha256",approved,error="FileExistsError")
        cmd("confirm",error="approved memory design differs")
        cpu("freeze","--approved-amendment-sha256",sha(amendment),"--development-record",devrec,error="FileExistsError")
        self.assertEqual(freeze.read_bytes(),record)
        self.assertEqual(cpu("verify").split(),[json.loads(record)["sha256"],"cpu"])
        cpu("verify",resource="memory",error="cannot confirm memory")
        for path,marker in [(amendment,"approved amendment"),(devrec,"development_record"),
                            (exp/"frozen/freezecand.json","frozen E-class table"),
                            (exp/"amended_eval.py","pilot inputs"),(exp/"cpu_protocol.py","pilot inputs"),
                            (results/"cpu/pilot-a-primary/precision.md","primary precision table"),
                            (results/"cpu/pilot-a-primary/dispersion.json","protocol freeze mismatch: precision")]:
            before = path.read_bytes()
            path.write_bytes(before+b"\n")
            cpu("confirm",error=marker)
            self.assertFalse((results/"confirmation").exists())
            self.assertFalse((results/"confirmation.claim").exists())
            path.write_bytes(before)
        listing_before = listing_d.read_bytes()   # a still-valid but different d listing fails the full verifier
        listing_d.write_bytes(listing_before+b"d\tinstance_usage\tinstance_usage-000000000998.parquet.gz\tAAAA\t1\n")
        cpu("verify",error="protocol freeze mismatch: source_identity")
        listing_d.write_bytes(listing_before)
        spread = results/"cpu/pilot-a-primary/dispersion.json"
        before = spread.read_bytes()
        spread.write_text(json.dumps(dict(json.loads(before),collections=99),indent=2,sort_keys=True)+"\n")
        cpu("confirm",error="primary precision dispersion differs from the pilot ledger")
        spread.write_bytes(before)
        freeze.write_bytes(record.replace(b'"dirty":', b'"altered":'))
        cpu("confirm",error="record hash differs")
        freeze.write_bytes(record)
        snapshots = [root/".state"/json.loads((results/"cpu"/f"extraction-audit-{c}/passed.json").read_text())["snapshot"]
                     for c in "bcdefgh"]
        def direct(error, pass_fds=(), **extra):
            result = subprocess.run([sys.executable,"-B","run.py","--phase","confirm","--local-extraction",*snapshots,
                                     "--out",root/"direct"],cwd=exp,env=dict(env,ONE_REPORT_RESOURCE="cpu",**extra),
                                    capture_output=True,text=True,pass_fds=pass_fds)
            self.assertNotEqual(result.returncode,0)
            self.assertIn(error,result.stderr)
            self.assertFalse((root/"direct").exists())
        direct("only through cpu_protocol.py confirm")
        # The CLI freeze is staged, so the single pass is disabled (codex review6 item 3). The single-pass checks below
        # and the staged-equals-single comparison run on a single-pass freeze made for the fixture.
        cpu("confirm",error="staged mode only")
        freeze.unlink()
        subprocess.run([sys.executable,"-B","-c","import cpu_protocol as c,sys; c.freeze(sys.argv[1],sys.argv[2],mode='single-pass')",
                        sha(amendment),devrec],cwd=exp,env=dict(env,ONE_REPORT_RESOURCE="cpu"),check=True)
        record = freeze.read_bytes()
        self.assertEqual(json.loads(record)["record"]["confirmation_mode"],"single-pass")
        cpu("stage","fit","b",error="not in the staged mode")
        cpu("confirm","--retry","nothing to repeat",error="unpublished claim")
        # An interrupted confirmation leaves its claim: repeating needs a stated reason and the same inputs.
        subprocess.run([sys.executable,"-B","-c","import cpu_protocol as c; c.claim(c.verify_freeze()[0],None,'lost')"],
                       cwd=exp,env=dict(env,ONE_REPORT_RESOURCE="cpu"),check=True)
        direct("only through cpu_protocol.py confirm",ONE_REPORT_CONFIRM_TOKEN="guess")
        direct("claim lock",ONE_REPORT_CONFIRM_TOKEN="lost")   # the claim's token, but nobody holds the lock
        import fcntl
        with (results/"confirmation.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            fd = dict(pass_fds=(lock.fileno(),),ONE_REPORT_CONFIRM_TOKEN="lost",
                      ONE_REPORT_CONFIRM_LOCK_FD=str(lock.fileno()))
            used = results/".confirm-attempt-1"
            used.mkdir()
            (used/"scorer").write_text("1\n")
            direct("already used",**fd)                         # held lock and right token, but used once
            shutil.rmtree(used)
            with (results/"confirmation.lock").open("a") as independent:   # same file, own description
                direct("claim lock",pass_fds=(independent.fileno(),),ONE_REPORT_CONFIRM_TOKEN="lost",
                       ONE_REPORT_CONFIRM_LOCK_FD=str(independent.fileno()))
            with open(os.devnull) as other:
                direct("claim lock",pass_fds=(other.fileno(),),ONE_REPORT_CONFIRM_TOKEN="lost",
                       ONE_REPORT_CONFIRM_LOCK_FD=str(other.fileno()))   # a descriptor, but not the lock
        cpu("confirm",error="FileExistsError")
        # A receipt corrected while the scorer loads fails the attempt before anything is opened.
        receipt = results/"cpu/extraction-audit-d/passed.json"
        before = receipt.read_bytes()
        (results/".confirm-attempt-1").mkdir(mode=0o700)
        receipt.write_bytes(before+b" ")
        opening = subprocess.run([sys.executable,"-B","-c","import cpu_protocol; cpu_protocol.mark_opened()"],
                                 cwd=exp,env=dict(env,ONE_REPORT_RESOURCE="cpu"),capture_output=True,text=True)
        self.assertIn("nothing was scored",opening.stderr)
        self.assertFalse((results/".confirm-attempt-1/opened").exists())
        receipt.write_bytes(before)
        (results/".confirm-attempt-1").rmdir()
        cpu("confirm","--retry"," ",error="needs a reason")
        holder = subprocess.Popen([sys.executable,"-c","import fcntl,sys,time;f=open(sys.argv[1],'a');"
                                   "fcntl.flock(f,fcntl.LOCK_EX);print('held',flush=True);time.sleep(120)",
                                   results/"confirmation.lock"],stdout=subprocess.PIPE,text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(),"held")
            cpu("confirm","--retry","overlap",error="in progress")
        finally:
            holder.kill()
            holder.wait()
            holder.stdout.close()
        # Inputs are audited before the claim, so a faulty snapshot consumes no attempt.
        extra = snapshots[2]/"usage/extra.parquet"
        extra.touch()
        cpu("confirm","--retry","fixture snapshot drift",error="audit hashes differ")
        extra.unlink()
        self.assertEqual(len((results/"confirmation.claim").read_text().splitlines()),1)
        # An abruptly killed attempt is swept into hashed evidence by the next retry.
        abandoned = results/".confirm-attempt-1"
        abandoned.mkdir(mode=0o700)
        (abandoned/"partial.ndjson").write_text("x\n")
        # A corrected receipt may be rebound while no attempt has opened outcomes. This attempt then fails
        # inside the replay, after opening, and keeps its evidence, hashed, under confirmation-failed-N.
        receipt.write_bytes(before+b" ")
        cpu("confirm","--retry","fixture worker failure",error="must be positive",ONE_REPORT_WORKERS="0")
        swept = json.loads((results/"confirmation-failed-1/attempt.json").read_text())
        self.assertIn("abandoned",swept["error"])
        self.assertEqual(swept["files"],{"partial.ndjson":sha(results/"confirmation-failed-1/partial.ndjson")})
        entries = [json.loads(x) for x in (results/"confirmation.claim").read_text().splitlines()]
        self.assertEqual([e["rebound_inputs"] for e in entries[1:]],[True])
        failed = results/"confirmation-failed-2"
        self.assertTrue((failed/"opened").exists())
        self.assertEqual(oct(failed.stat().st_mode & 0o777),"0o700")
        evidence = json.loads((failed/"attempt.json").read_text())
        self.assertTrue({"scorer","confirmation/cpu/issues.ndjson"} <= set(evidence["files"]))
        for name,value in evidence["files"].items():
            self.assertEqual(sha(failed/name),value)
        self.assertFalse((results/"confirmation").exists())
        receipt.write_bytes(before)
        cpu("confirm","--retry","original receipt",error="after outcomes were opened")
        receipt.write_bytes(before+b" ")
        cpu("confirm","--retry","fixture interruption")
        receipt.write_bytes(before)
        cpu("confirm","--retry","again",error="FileExistsError")  # published: never again
        cpu("confirm",error="FileExistsError")
        direct("only through cpu_protocol.py confirm")
        out = results/"confirmation"
        summary = json.loads((out/"confirmation.json").read_text())
        decisions = json.loads((out/"decisions.json").read_text())
        self.assertEqual(json.loads((out/"cpu/protocol.json").read_text()),
                         dict(freeze_sha256=json.loads(record)["sha256"],scope="cpu"))
        self.assertEqual(decisions["cells"],list("defgh"))
        self.assertEqual(decisions["inputs"]["cpu"]["path"],"cpu/ledger.ndjson")
        status = dict(summary["sequence"])
        self.assertEqual(status["cpu/E-class-Autopilot-style-instance"],"not_applicable")
        self.assertEqual(status["memory/E-Autopilot-style"],"not_applicable")
        self.assertEqual(summary["primary"],status["cpu/E-class-Autopilot-style"])
        self.assertEqual(len((results/"confirmation.claim").read_text().splitlines()),3)
        self.assertEqual(summary["attempt"],3)
        # Every published file is bound, journals and diagnostics included.
        listed = summary["files"]
        self.assertEqual(set(listed),{str(p.relative_to(out)) for p in out.rglob("*")
                                      if p.is_file() and p.name!="confirmation.json"})
        self.assertTrue({"cpu/diagnostics.json","cpu/issues.ndjson","cpu/closes.ndjson"} <= set(listed))
        for name,value in listed.items():
            self.assertEqual(sha(out/name),value)
        self.assertFalse(list(results.glob(".confirm-attempt-*")))
        # Staged confirmation on the same audited inputs: byte-identical results, one cell at a time.
        single = root/"single-confirmation"
        out.rename(single)
        (results/"confirmation.claim").unlink()
        shutil.rmtree(results/"confirmation-failed-1")
        shutil.rmtree(results/"confirmation-failed-2")
        freeze.unlink()
        cpu("freeze","--approved-amendment-sha256",sha(amendment),"--development-record",devrec)
        self.assertEqual(json.loads(freeze.read_text())["record"]["confirmation_mode"],"staged")
        self.staged(root, exp, results, env, cpu, snapshots, single)
        shutil.rmtree(results/"confirmation")
        shutil.rmtree(results/"staged")
        freeze.unlink()

    def staged(self, root, exp, results, env, cpu, snapshots, single):
        out = results/"confirmation"
        def sha(path):
            return hashlib.sha256(path.read_bytes()).hexdigest()
        def log_entries():
            return [json.loads(x) for x in (results/"staged/stages.log").read_text().splitlines()]
        nothing = "0"*64
        # Git evidence, committed in the fixture's private repository (codex review6 items 3-4).
        git_env = dict(env, GIT_INDEX_FILE=str(root/"evidence.index"), GIT_AUTHOR_NAME="fixture",
                       GIT_AUTHOR_EMAIL="fixture@invalid", GIT_COMMITTER_NAME="fixture", GIT_COMMITTER_EMAIL="fixture@invalid")
        def g(*args, data=None):
            return subprocess.run(["git",*args],cwd=root,env=git_env,input=data,capture_output=True,
                                  check=True).stdout.decode().strip()
        def commit(parent, files):
            g("read-tree",parent)
            for path,data in files.items():
                blob = g("hash-object","-w","--stdin",data=data)
                g("update-index","--add","--cacheinfo",f"100644,{blob},{path}")
            return g("commit-tree",g("write-tree"),"-p",parent,"-m","fixture evidence")
        # The freeze packet (EVID) and its review (REVIEW: only adds review.json, decision GO for this EVID).
        frozen_file = results/"protocol-freeze.json"
        envelope = json.loads(frozen_file.read_text())
        EXEC = envelope["record"]["chains"]["cpu"]["revision"]
        P = "research/evidence/cpu-freeze-T"
        packet = {f"{P}/protocol-freeze.json": frozen_file.read_bytes(), f"{P}/execution-revision.txt": (EXEC+"\n").encode(),
                  f"{P}/freeze-record.sha256": (envelope["sha256"]+"\n").encode(),
                  f"{P}/protocol-freeze.json.sha256": f"{sha(frozen_file)}  protocol-freeze.json\n".encode()}
        def review(evid, **change):
            body = dict(evidence_commit=evid, execution_revision=EXEC, freeze_sha256=envelope["sha256"], decision="GO",
                        reviewer="Codex", source=".state/codex/freeze-review.out", utc="2026-12-14T00:00:00Z")
            return {f"{P}/review.json": json.dumps(dict(body,**change)).encode()}
        EVID = commit(EXEC,packet)
        REVIEW = commit(EVID,review(EVID))
        cpu("stage","evaluate","d",error="needs --campaign-evidence")
        cpu("stage","evaluate","d","--campaign-evidence","1"*40,error="open the campaign")
        cpu("ready","d","--campaign-evidence","1"*40,error="open the campaign")
        table = results/"cpu/pilot-a-primary/precision.md"
        before = table.read_bytes()
        table.write_bytes(before+b"\n")
        cpu("stage","fit","b",error="primary precision table")      # the light verifier binds it as well
        table.write_bytes(before)
        cpu("stage","fit","d",error="does not take cell d")
        cpu("reduce-fit",error="complete.json")
        cpu("stage","fit","b",error="disk gate for b",ONE_REPORT_DISK_MARGIN_GB="1e9")   # refused before any claim
        cpu("stage","fit","b",error="disk gate for b: no host limits file",    # fails closed
            ONE_REPORT_HOST_LIMITS=str(root/"missing.env"))
        self.assertFalse((results/"staged/stages.log").exists())
        cpu("ready","b","--audit")
        cpu("stage","fit","b")
        cpu("stage","fit","b",error="FileExistsError")
        cpu("ready","b",error="FileExistsError")
        state = json.loads(cpu("verify-staged"))
        self.assertEqual((set(state["parts"]),state["fit_sha256"],state["campaign_sha256"]),({"b"},None,None))
        self.assertEqual(state["parts"]["b"],sha(results/"staged/b/part/complete.json"))
        self.assertEqual(state["freeze_sha256"],json.loads((results/"protocol-freeze.json").read_text())["sha256"])
        # A part is checked against the stage log: kind, freeze and attempt.
        stage_log = results/"staged/stages.log"
        logged = stage_log.read_bytes()
        stage_log.write_text(json.dumps(dict(json.loads(logged), attempt=2))+"\n")
        cpu("verify-staged",error="not its last logged attempt")
        stage_log.write_text(json.dumps(dict(json.loads(logged), stage="evaluate-cell"))+"\n")
        cpu("verify-staged",error="not its last logged attempt")
        stage_log.write_bytes(logged)
        cpu("stage","fit","c","--retry","nothing to repeat",error="needs an earlier attempt")
        shutil.rmtree(results/"staged/c")
        cpu("stage","fit","c")
        cpu("open-campaign","--evidence-commit",EVID,"--review-commit",REVIEW,error="fit.json")
        cpu("reduce-fit")
        fit = results/"staged/fit.json"
        before = fit.read_bytes()
        fit.write_bytes(json.dumps(dict(json.loads(before), spread=123.0)).encode())   # a stale or edited fit
        cpu("open-campaign","--evidence-commit",EVID,"--review-commit",REVIEW,error="not the reduction of the sealed b and c parts")
        index = json.loads(before)
        fit.write_bytes(json.dumps(dict(index, pooled=float(index["pooled"]))).encode())   # equal value, wrong type
        cpu("open-campaign","--evidence-commit",EVID,"--review-commit",REVIEW,error="not the reduction of the sealed b and c parts")
        fit.write_bytes(before)
        # The campaign must carry the freeze's source identities: a different, still-valid d listing is refused.
        listing = root/"data/google-clusterdata-2019/v3/processed/d/source-inventory.tsv"
        full = listing.read_bytes()
        listing.write_bytes(full+b"d\tinstance_usage\tinstance_usage-000000000998.parquet.gz\tAAAA\t1\n")
        cpu("open-campaign","--evidence-commit",EVID,"--review-commit",REVIEW,error="source listing or input manifest of d differs from the freeze's")
        listing.write_bytes(full)
        cpu("open-campaign",error="required: --evidence-commit, --review-commit")
        cpu("open-campaign","--evidence-commit","HEAD","--review-commit","HEAD",error="full lower-case commit id")
        listing = root/"data/google-clusterdata-2019/v3/processed/f/source-inventory.tsv"
        full = listing.read_bytes()
        listing.write_bytes(b"".join(line+b"\n" for line in full.splitlines() if b"\tinstance_usage\t" not in line))
        cpu("open-campaign","--evidence-commit",EVID,"--review-commit",REVIEW,error="source listing for f lacks instance_usage shards")
        listing.write_bytes(full)
        manifest = root/"data/google-clusterdata-2019/v3/manifest.tsv"
        rows = manifest.read_bytes()
        manifest.write_bytes(rows+b"a\tinstance_usage\tinstance_usage-000000000999.parquet.gz\tAAAA\t1\n")
        cpu("open-campaign","--evidence-commit",EVID,"--review-commit",REVIEW,error="downloader rows differ from its audited input manifest")
        manifest.write_bytes(rows)
        def refused_opening(evid, rev, error):
            cpu("open-campaign","--evidence-commit",evid,"--review-commit",rev,error=error)
            self.assertFalse((results/"staged/campaign.json").exists())
        refused_opening(EXEC,REVIEW,"descendant of the execution revision")
        refused_opening(EVID,EVID,"descendant of the evidence commit")
        refused_opening(EVID,commit(EVID,review(EVID,decision="HOLD")),"does not approve")
        refused_opening(EVID,commit(EVID,review(EXEC)),"does not approve")
        refused_opening(EVID,commit(EVID,{**review(EVID),f"{P}/notes.txt":b"x"}),"must only add")
        bad = commit(EXEC,{**packet,f"{P}/protocol-freeze.json":frozen_file.read_bytes()+b" "})
        refused_opening(bad,commit(bad,review(bad)),"differs from the live freeze")
        early = commit(EXEC,{**packet,**review(nothing)})          # review.json already in the packet: modified, not added
        refused_opening(early,commit(early,review(early)),"must only add")
        cpu("open-campaign","--evidence-commit",EVID,"--review-commit",REVIEW)
        cpu("open-campaign","--evidence-commit",EVID,"--review-commit",REVIEW,error="FileExistsError")
        campaign_file = results/"staged/campaign.json"
        campaign = json.loads(campaign_file.read_text())
        H = sha(campaign_file)
        self.assertEqual(campaign["sources"],envelope["record"]["source_identity"])
        self.assertEqual((campaign["evidence_commit"],campaign["review_commit"]),(EVID,REVIEW))
        # The campaign evidence commit (CE) only adds campaign.json, its checksum and the digest summary.
        summary = cpu("verify-staged").encode()
        self.assertEqual(json.loads(summary)["verification"],"local")       # before CE exists: a local verification
        added = {f"{P}/campaign.json": campaign_file.read_bytes(), f"{P}/campaign.json.sha256": f"{H}  campaign.json\n".encode(),
                 f"{P}/staged-digests.json": summary}
        CE = commit(REVIEW,added)
        for other,error in ((REVIEW,"descendant of the review commit"),(commit(EVID,added),"descendant of the review commit"),
                            (commit(REVIEW,{**added,f"{P}/notes.txt":b"x"}),"must only add"),
                            (commit(REVIEW,{**added,**review(EVID,reviewer="someone else")}),"must only add"),
                            (commit(REVIEW,{f"{P}/campaign.json":added[f"{P}/campaign.json"]}),"must only add"),
                            (commit(REVIEW,{k:v for k,v in added.items() if not k.endswith("staged-digests.json")}),
                             "must only add"),                               # the digest summary is required
                            (commit(REVIEW,{**added,f"{P}/staged-digests.json":b"{"}),"unexpected layout"),
                            (commit(REVIEW,{**added,f"{P}/staged-digests.json":json.dumps(
                                {k:v for k,v in json.loads(summary).items() if k!="stage_log_sha256"}).encode()}),
                             "unexpected layout"),
                            *((commit(REVIEW,{**added,f"{P}/staged-digests.json":json.dumps(
                                dict(json.loads(summary),**{key:value})).encode()}),
                               f"differs from the opened campaign: {key}")
                              for key,value in (("verification","committed"),("freeze_sha256",nothing),
                                                ("campaign_sha256",nothing),("fit_sha256",nothing),
                                                ("parts",dict(json.loads(summary)["parts"],b=nothing)),
                                                ("receipts",dict(json.loads(summary)["receipts"],c=nothing)),
                                                ("stage_log_sha256",nothing))),
                            (commit(REVIEW,{**added,f"{P}/campaign.json.sha256":b"x  campaign.json\n"}),"checksum differs"),
                            (commit(REVIEW,{**added,f"{P}/campaign.json":campaign_file.read_bytes()+b" "}),
                             "live campaign.json differs from the committed campaign")):
            cpu("ready","d","--campaign-evidence",other,error=error)
        stale = commit(REVIEW,{**added,f"{P}/campaign.json":campaign_file.read_bytes()+b" ",
                               f"{P}/campaign.json.sha256":f"{hashlib.sha256(campaign_file.read_bytes()+b' ').hexdigest()}  campaign.json\n".encode()})
        self.assertEqual(json.loads(cpu("verify-staged","--campaign-evidence",CE))["campaign_sha256"],H)
        cpu("verify-staged","--campaign-evidence",stale,error="live campaign.json differs from the committed campaign")
        cpu("stage","fit","c",error="the fit is already reduced")
        cpu("confirm",error="staged mode only")
        result = subprocess.run([sys.executable,"-B","run.py","--phase","confirm","--stage","evaluate-cell",
                                 "--fit",results/"staged/fit.json","--local-extraction",snapshots[2],
                                 "--out",root/"direct"],cwd=exp,env=dict(env,ONE_REPORT_RESOURCE="cpu"),
                                capture_output=True,text=True)
        self.assertIn("only through cpu_protocol.py stage",result.stderr)
        self.assertFalse((root/"direct").exists())
        cpu("finalize",error="required: --campaign-evidence")
        cpu("finalize","--campaign-evidence",CE,error="complete.json")
        # Refusals before any claim (codex freeze-runbook item 4): out of order, another committed campaign, a
        # replaced fit or campaign. None writes the stage log.
        cpu("stage","evaluate","e","--campaign-evidence",CE,error="evaluate d-h in order: d has no sealed part")
        cpu("ready","e","--campaign-evidence",CE,error="evaluate d-h in order")
        cpu("stage","evaluate","d","--campaign-evidence",stale,error="live campaign.json differs from the committed campaign")
        logged = stage_log.read_bytes()
        fit_bytes = fit.read_bytes()
        fit.write_bytes(fit_bytes+b"\n")
        cpu("stage","evaluate","d","--campaign-evidence",CE,error="campaign differs from the fit")
        cpu("ready","d","--campaign-evidence",CE,error="campaign differs from the fit")
        fit.write_bytes(fit_bytes)
        campaign_bytes = campaign_file.read_bytes()
        campaign_file.write_bytes(campaign_bytes+b" ")
        cpu("stage","evaluate","d","--campaign-evidence",CE,error="live campaign.json differs from the committed campaign")
        campaign_file.write_bytes(campaign_bytes)
        self.assertEqual(stage_log.read_bytes(),logged)
        self.assertFalse((results/"staged/d").exists())
        cpu("ready","d","--campaign-evidence",CE,"--audit")
        # An evaluation interrupted after opening keeps its evidence; a retry needs a reason and the same receipt.
        cpu("stage","evaluate","d","--campaign-evidence",CE,error="must be positive",ONE_REPORT_WORKERS="0")
        failed = results/"staged/d/failed-1"
        self.assertTrue((failed/"opened").exists())
        self.assertEqual(oct(failed.stat().st_mode & 0o777),"0o700")
        self.assertIn("CalledProcessError",json.loads((failed/"attempt.json").read_text())["error"])
        cpu("stage","evaluate","d","--campaign-evidence",CE,error="--retry needs a reason")
        cpu("stage","evaluate","e","--campaign-evidence",CE,"--retry","nothing to repeat",error="in order")
        receipt = results/"cpu/extraction-audit-d/passed.json"
        before = receipt.read_bytes()
        receipt.write_bytes(before+b" ")
        cpu("stage","evaluate","d","--campaign-evidence",CE,"--retry","corrected receipt",
            error="changed after its outcomes were opened")
        receipt.write_bytes(before)
        cpu("stage","evaluate","d","--campaign-evidence",CE,"--retry","fixture worker failure")
        # A crash after the part was published but before the attempt's cleanup leaves attempt-2 behind: the part
        # is complete, verify-staged accepts it, and the next cell goes on.
        crashed = results/"staged/d/attempt-2"
        crashed.mkdir(mode=0o700)
        for marker in ("scorer","opened"):
            (crashed/marker).write_text("1\n")
        state = json.loads(cpu("verify-staged","--campaign-evidence",CE))
        self.assertEqual(state["parts"]["d"],sha(results/"staged/d/part/complete.json"))
        cpu("ready","d","--campaign-evidence",CE,error="FileExistsError")
        # The child scorer repeats the launcher's admission against the campaign digest its claim recorded.
        import fcntl
        logged = stage_log.read_bytes()
        entry = dict(utc="fixture", stage="evaluate-cell", cell="e", attempt=1, retry=None,
                     freeze_sha256=campaign["freeze_sha256"], receipt=sha(results/"cpu/extraction-audit-e/passed.json"),
                     fit_sha256=campaign["fit_sha256"], campaign_sha256=nothing, campaign_evidence=CE,
                     token_sha256=hashlib.sha256(b"tok").hexdigest())
        stage_log.write_bytes(logged+(json.dumps(entry)+"\n").encode())
        (results/"staged/e/attempt-1").mkdir(parents=True,mode=0o700)
        with (results/"confirmation.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            child = subprocess.run([sys.executable,"-B","run.py","--phase","confirm","--stage","evaluate-cell",
                                    "--fit",results/"staged/fit.json","--local-extraction",snapshots[3],
                                    "--out",root/"direct"],cwd=exp,pass_fds=(lock.fileno(),),
                                   env=dict(env,ONE_REPORT_RESOURCE="cpu",ONE_REPORT_CONFIRM_TOKEN="tok",
                                            ONE_REPORT_CONFIRM_LOCK_FD=str(lock.fileno())),capture_output=True,text=True)
        self.assertIn("the committed campaign differs from the stage claim's",child.stderr)
        self.assertFalse((results/"staged/e/attempt-1/scorer").exists())
        self.assertFalse((root/"direct").exists())
        stage_log.write_bytes(logged)
        shutil.rmtree(results/"staged/e")
        # A different source listing for an unattempted cell, still consistent for its own audit, is refused.
        listing = root/"data/google-clusterdata-2019/v3/processed/e/source-inventory.tsv"
        before = listing.read_bytes()
        listing.write_bytes(before+b"x\tinstance_usage\tinstance_usage-000000000999.parquet.gz\tAAAA\t1\n")
        cpu("stage","evaluate","e","--campaign-evidence",CE,error="differs from the campaign's")
        listing.write_bytes(before)
        log = [json.loads(x) for x in (results/"staged/stages.log").read_text().splitlines()]
        self.assertEqual([(e["cell"],e["attempt"]) for e in log if e["cell"]=="d"],[("d",1),("d",2)])
        cpu("stage","evaluate","e","--campaign-evidence",CE)
        # An evaluation part checked against its stage-log entry: the fit it was claimed with.
        logged = stage_log.read_bytes()
        stage_log.write_text("".join(json.dumps(dict(e, fit_sha256=nothing) if e["cell"]=="e" else e)+"\n"
                                     for e in log_entries()))
        cpu("verify-staged","--campaign-evidence",CE,error="the evaluation part for e used a different fit")
        cpu("stage","evaluate","f","--campaign-evidence",CE,error="the evaluation part for e used a different fit")
        stage_log.write_bytes(logged)
        for cell in "fgh":
            cpu("stage","evaluate",cell,"--campaign-evidence",CE)
        cpu("stage","evaluate","d","--campaign-evidence",CE,error="FileExistsError")
        state = json.loads(cpu("verify-staged","--campaign-evidence",CE))
        self.assertEqual(state["verification"],"committed")
        cpu("verify-staged",error="evaluation attempts exist: verify-staged needs --campaign-evidence")
        self.assertEqual(sorted(state["parts"]),list("bcdefgh"))
        self.assertEqual(state["stage_log_sha256"],sha(stage_log))
        sealed = results/"staged/b/part/complete.json"
        before = sealed.read_bytes()
        sealed.write_bytes(json.dumps(dict(json.loads(before), attempt=9)).encode())   # a part from another run
        cpu("finalize","--campaign-evidence",CE,error="differ from those the campaign opened with")
        sealed.write_bytes(before)
        part = results/"staged/e/part/ledger.ndjson"
        before = part.read_bytes()
        part.write_bytes(before+b"\n")
        cpu("finalize","--campaign-evidence",CE,error="differs from its completion record")
        part.write_bytes(before)
        cpu("finalize","--campaign-evidence",stale,error="live campaign.json differs from the committed campaign")
        cpu("verify-final","--campaign-evidence",CE,error="holds no final seal")
        cpu("finalize","--campaign-evidence",CE)
        cpu("finalize","--campaign-evidence",CE,error="FileExistsError")
        # One verifier for the just-finalized and any existing result (codex review7 item 1).
        self.assertEqual(cpu("verify-final","--campaign-evidence",CE).strip(),sha(out/"confirmation.json"))
        twin = commit(CE,{})                                   # same campaign files, another commit: not the sealed one
        cpu("verify-final","--campaign-evidence",twin,error="the final seal differs from this campaign and its parts: campaign_evidence")
        cpu("verify-final","--campaign-evidence",stale,error="live campaign.json differs from the committed campaign")
        cpu("verify-final",error="required: --campaign-evidence")
        out.rename(root/"sealed-confirmation")
        out.mkdir()                                            # an empty output directory
        cpu("verify-final","--campaign-evidence",CE,error="holds no final seal")
        out.rmdir()
        (root/"sealed-confirmation").rename(out)
        report = out/"cpu/report.md"
        before = report.read_bytes()
        report.write_bytes(before+b"\n")
        cpu("verify-final","--campaign-evidence",CE,error="differs from the file hashes in its final seal")
        report.write_bytes(before)
        (out/"extra.txt").write_text("x\n")
        cpu("verify-final","--campaign-evidence",CE,error="does not hold the finalizer's files: missing [], extra ['extra.txt']")
        (out/"extra.txt").unlink()
        # A file removed together with its entry in the seal (codex review8): the finalizer's file set still binds.
        seal_file = out/"confirmation.json"
        seal_bytes = seal_file.read_bytes()
        decisions_bytes = (out/"decisions.json").read_bytes()
        seal = json.loads(seal_bytes)
        del seal["files"]["decisions.json"]
        (out/"decisions.json").unlink()
        seal_file.write_text(json.dumps(seal))
        cpu("verify-final","--campaign-evidence",CE,error="does not hold the finalizer's files: missing ['decisions.json']")
        seal_file.write_bytes(seal_bytes)
        (out/"decisions.json").write_bytes(decisions_bytes)
        cpu("verify-final","--campaign-evidence",CE)
        for name in ("decisions.json","cpu/ledger.ndjson","cpu/issues.ndjson","cpu/closes.ndjson",
                     "cpu/diagnostics.json","cpu/development.json","cpu/report.md"):
            self.assertEqual((out/name).read_bytes(),(single/name).read_bytes(),name)
        staged_summary = json.loads((out/"cpu/summary.json").read_text())
        single_summary = json.loads((single/"cpu/summary.json").read_text())
        self.assertNotEqual(staged_summary.pop("input_sha256"),single_summary.pop("input_sha256"))
        self.assertEqual(staged_summary,single_summary)
        record = json.loads((out/"confirmation.json").read_text())
        self.assertEqual((record["scope"],record["primary"]),("cpu-staged",json.loads((single/"confirmation.json").read_text())["primary"]))
        self.assertEqual(json.loads((out/"cpu/protocol.json").read_text())["scope"],"cpu-staged")
        for name,value in record["files"].items():
            self.assertEqual(hashlib.sha256((out/name).read_bytes()).hexdigest(),value)
