"""Tests for the figure generators and the TeX checker. All confirmation inputs here are synthetic
fixtures written to a temporary directory; no real d-h result exists or is read.

Run from paper/figures: python3 -B -m unittest -v test_figures
"""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
import tempfile
import unittest

import cells
import check_release
import check_tex
import dev_data
import funnel
import interval_plot
import ladder

HERE = Path(__file__).resolve().parent
CONTRAST = cells.CONTRAST


def canonical(record):
    """The protocol's canonical record digest (protocol.checksum), restated for the fixtures."""
    return sha256(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def run(main, *args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


def synthetic_decision(cells_points, ledger="0" * 64, status="point_criterion_unmet"):
    per_cell = {c: [p, 0.0, 0.0, 0.0] for c, p in cells_points.items()}
    defined = [p for p in cells_points.values() if p is not None]
    point = sum(defined) / len(defined) if len(defined) == len(cells_points) else None
    primary = dict(contrast=CONTRAST, status=status, per_cell=per_cell, point=[point, 0, 0, 0],
                   reduction_interval=None if point is None else [point - 0.01, point + 0.01],
                   upper=[0.001, 0.0, 0.5])
    if status == "unevaluable":
        primary = dict(contrast=CONTRAST, status=status, reason="Autopilot-style or E-class missing")
    return dict(rule="amendment-autopilot-primary", draws=10000, seed=20261124, cells=sorted(cells_points),
                primary=status, inputs=dict(cpu=dict(path="cpu/ledger.ndjson", sha256=ledger)),
                contrasts=[primary, dict(contrast="cpu/E-class-Autopilot-style-instance", status="not_applicable")])


def synthetic_sidecar(cells_points, decision_path=None, ledger="0" * 64):
    side = dict(contrast=CONTRAST, draws=10000, seed=20261124, input=dict(sha256=ledger),
                cells={c: dict(point=[p, 0.0, 0.0, 0.0],
                               reduction_interval=None if p is None else [p - 0.02, p + 0.02])
                       for c, p in cells_points.items()})
    if decision_path is not None:
        side["decisions"] = dict(sha256=sha256(Path(decision_path).read_bytes()).hexdigest())
    return side


POINTS = dict(d=0.01, e=-0.005, f=0.03, g=0.0, h=0.12)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, obj):
        path = self.dir / name
        path.write_text(json.dumps(obj))
        return path

    def sealed(self, points, status="point_criterion_unmet"):
        """A synthetic sealed confirmation: results/{protocol-freeze.json, confirmation/{decisions.json,
        confirmation.json, cpu/ledger.ndjson}}, laid out as cpu_protocol confirm/finalize writes it. The freeze
        envelope's digest is the canonical one, computed here independently of protocol.checksum."""
        freeze_record = dict(schema="cpu-scope/1", scope="cpu", synthetic=True)
        freeze = canonical(freeze_record)
        results = self.dir / "results"
        out = results / "confirmation"
        (out / "cpu").mkdir(parents=True)
        ledger = out / "cpu" / "ledger.ndjson"
        ledger.write_text("SYNTHETIC\n")
        ledger_sha = sha256(ledger.read_bytes()).hexdigest()
        record = synthetic_decision(points, ledger=ledger_sha, status=status)
        decision = out / "decisions.json"
        decision.write_text(json.dumps(record))
        files = {p.relative_to(out).as_posix(): sha256(p.read_bytes()).hexdigest()
                 for p in sorted(out.rglob("*")) if p.is_file()}
        (out / "confirmation.json").write_text(json.dumps(dict(
            scope="cpu-staged", freeze_sha256=freeze, primary=record["primary"],
            sequence=[[c["contrast"], c["status"]] for c in record["contrasts"]], files=files)))
        (results / "protocol-freeze.json").write_text(json.dumps(dict(sha256=freeze, record=freeze_record)))
        sidecar = self.write("side.json", synthetic_sidecar(points, decision, ledger=ledger_sha))
        return decision, sidecar


class CellsFigure(Fixture):
    def test_missing_decision_is_placeholder_in_draft_and_fatal_in_release(self):
        missing = self.dir / "decisions.json"
        code, out, _ = run(cells.main, "--decisions", str(missing), "--sidecar", str(self.dir / "s.json"))
        self.assertEqual(code, 0)
        self.assertIn("DRAFT PLACEHOLDER", out)
        self.assertEqual(check_tex.check(out), [])
        code, out, err = run(cells.main, "--release", "--decisions", str(missing), "--sidecar", "x")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("missing", err)

    def test_confirmation_renders_and_checks(self):
        decision, sidecar = self.sealed(POINTS)
        code, out, err = run(cells.main, "--release", "--decisions", str(decision), "--sidecar", str(sidecar))
        self.assertEqual(code, 0, err)
        self.assertEqual(check_tex.check(out), [])
        for cell in "defgh":
            self.assertIn(f"Cell {cell}", out)
        self.assertIn("Equal-cell (d--h)", out)
        self.assertIn(r"10\% point criterion", out)
        self.assertIn(r"\multiput", out)    # dashed 10% line
        self.assertIn(r"\rule{4.5pt}{4.5pt}", out)  # pooled square

    def test_wrong_cohort_fails_in_both_builds(self):
        dev = dict(a=0.01, b=0.02)
        decision = self.write("decisions.json", synthetic_decision(dev))
        sidecar = self.write("side.json", synthetic_sidecar(dev, decision))
        for extra in ((), ("--release",)):
            code, _, err = run(cells.main, *extra, "--decisions", str(decision), "--sidecar", str(sidecar))
            self.assertEqual(code, 1)
            self.assertIn("not the confirmatory cells", err)

    def test_sidecar_mismatch_fails(self):
        decision = self.write("decisions.json", synthetic_decision(POINTS))
        shifted = dict(POINTS, f=0.031)
        sidecar = self.write("side.json", synthetic_sidecar(shifted, decision))
        code, _, err = run(cells.main, "--decisions", str(decision), "--sidecar", str(sidecar))
        self.assertEqual(code, 1)
        self.assertIn("point differs", err)
        other = self.write("other.json", synthetic_sidecar(POINTS, decision, ledger="1" * 64))
        code, _, err = run(cells.main, "--decisions", str(decision), "--sidecar", str(other))
        self.assertEqual(code, 1)

    def test_missing_sidecar_draft_note_release_fail(self):
        decision = self.write("decisions.json", synthetic_decision(POINTS))
        code, out, _ = run(cells.main, "--decisions", str(decision), "--sidecar", str(self.dir / "none"))
        self.assertEqual(code, 0)
        self.assertIn("per-cell intervals pending", out)
        self.assertEqual(check_tex.check(out), [])
        code, _, _ = run(cells.main, "--release", "--decisions", str(decision), "--sidecar", str(self.dir / "none"))
        self.assertEqual(code, 1)

    def test_release_requires_sidecar_verified_against_this_decision(self):
        decision, _ = self.sealed(POINTS)
        record = json.loads(decision.read_text())
        sidecar = self.write("side2.json", synthetic_sidecar(POINTS, ledger=record["inputs"]["cpu"]["sha256"]))
        code, _, err = run(cells.main, "--release", "--decisions", str(decision), "--sidecar", str(sidecar))
        self.assertEqual(code, 1)
        self.assertIn("not verified", err)

    def test_release_requires_the_sealed_confirmation(self):
        decision = self.write("decisions.json", synthetic_decision(POINTS))   # no seal beside it
        sidecar = self.write("side.json", synthetic_sidecar(POINTS, decision))
        code, _, err = run(cells.main, "--release", "--decisions", str(decision), "--sidecar", str(sidecar))
        self.assertEqual(code, 1)
        self.assertIn("no sealed confirmation", err)
        code, _, _ = run(cells.main, "--decisions", str(decision), "--sidecar", str(sidecar))
        self.assertEqual(code, 0)   # the draft build does not require the seal

    def test_release_refuses_a_decision_record_that_differs_from_the_seal(self):
        decision, sidecar = self.sealed(POINTS)
        record = json.loads(decision.read_text())
        record["contrasts"][0]["per_cell"]["h"][0] = 0.2          # edited after sealing
        decision.write_text(json.dumps(record))
        code, _, err = run(cells.main, "--release", "--decisions", str(decision), "--sidecar", str(sidecar))
        self.assertEqual(code, 1)
        self.assertIn("differs from the sealed", err)

    def test_release_refuses_another_freeze_or_ledger(self):
        decision, sidecar = self.sealed(POINTS)
        freeze = decision.parent.parent / "protocol-freeze.json"
        original = freeze.read_text()
        other = dict(schema="cpu-scope/1", scope="cpu", synthetic="another freeze")
        freeze.write_text(json.dumps(dict(sha256=canonical(other), record=other)))
        code, _, err = run(cells.main, "--release", "--decisions", str(decision), "--sidecar", str(sidecar))
        self.assertEqual(code, 1)
        self.assertIn("freeze digest", err)
        freeze.write_text(original)
        (decision.parent / "cpu" / "ledger.ndjson").write_text("CHANGED\n")
        code, _, err = run(cells.main, "--release", "--decisions", str(decision), "--sidecar", str(sidecar))
        self.assertEqual(code, 1)
        self.assertIn("ledger", err)

    def test_release_recomputes_the_freeze_digest(self):
        """An edited freeze record that keeps the sealed sha256 field is refused: the digest is recomputed."""
        decision, sidecar = self.sealed(POINTS)
        freeze = decision.parent.parent / "protocol-freeze.json"
        envelope = json.loads(freeze.read_text())
        self.assertEqual(cells.canonical_checksum(envelope["record"]), envelope["sha256"])
        envelope["record"]["synthetic"] = "edited after sealing"
        freeze.write_text(json.dumps(envelope))
        code, _, err = run(cells.main, "--release", "--decisions", str(decision), "--sidecar", str(sidecar))
        self.assertEqual(code, 1)
        self.assertIn("canonical digest", err)
        for bad in (dict(sha256=envelope["sha256"]), dict(sha256=envelope["sha256"], record=dict(scope="memory"))):
            freeze.write_text(json.dumps(bad))
            code, _, err = run(cells.main, "--release", "--decisions", str(decision), "--sidecar", str(sidecar))
            self.assertEqual(code, 1)
            self.assertIn(str(freeze), err)

    def test_sealed_unevaluable_primary_is_a_status_display(self):
        decision, sidecar = self.sealed(POINTS, status="unevaluable")
        for extra in ((), ("--release",)):
            code, out, err = run(cells.main, *extra, "--decisions", str(decision), "--sidecar", str(sidecar))
            self.assertEqual(code, 0, err)
            self.assertIn(r"\textbf{unevaluable}", out)
            self.assertNotIn(r"\pending", out)
            self.assertNotIn("DRAFT PLACEHOLDER", out)
            self.assertEqual(check_tex.check(out), [])

    def test_undefined_cell_gets_marker(self):
        points = dict(POINTS, e=None)
        decision = self.write("decisions.json", synthetic_decision(points))
        sidecar = self.write("side.json", synthetic_sidecar(points, decision))
        code, out, err = run(cells.main, "--decisions", str(decision), "--sidecar", str(sidecar))
        self.assertEqual(code, 0, err)
        self.assertIn("undefined: empty denominator", out)
        self.assertIn(r"\framebox(5,5){}", out)
        self.assertEqual(check_tex.check(out), [])

    def test_development_figure(self):
        code, out, err = run(cells.main, "--dev", str(HERE / "data" / "dev-cells.json"))
        self.assertEqual(code, 0, err)
        self.assertIn("DEVELOPMENT FIGURE", out)
        self.assertIn("Cell a (dev.)", out)
        self.assertIn("Cell b (dev.)", out)
        self.assertEqual(check_tex.check(out), [])
        code, _, _ = run(cells.main, "--dev", str(HERE / "data" / "dev-cells.json"), "--release")
        self.assertEqual(code, 1)


class LadderFigure(Fixture):
    def test_development_ladder(self):
        code, out, err = run(ladder.main, str(HERE / "data" / "dev-ladder.json"))
        self.assertEqual(code, 0, err)
        self.assertEqual(check_tex.check(out), [])
        self.assertIn("Cell a", out)
        self.assertIn("Cell b", out)
        self.assertEqual(out.count("E-class, achieved"), 2)
        self.assertIn(r"S1$\times$S2 wide", out)

    def test_data_sources_are_recorded(self):
        data = json.loads((HERE / "data" / "dev-ladder.json").read_text())
        for cell, values in data["cells"].items():
            self.assertIn(cell, "ab")
            self.assertRegex(values["ceiling"]["source"]["sha256"], "^[0-9a-f]{64}$")
            self.assertRegex(values["achieved"]["decision"]["sha256"], "^[0-9a-f]{64}$")
            self.assertTrue(all(r["menu"].endswith("+resize") for r in values["ceiling"]["rungs"]))
            for rung in values["ceiling"]["rungs"]:
                self.assertLessEqual(rung["saving"], rung["dual_bound"] + 1e-9)

    def test_missing_data(self):
        code, out, _ = run(ladder.main, str(self.dir / "none.json"))
        self.assertEqual(code, 0)
        self.assertIn("DRAFT PLACEHOLDER", out)
        code, _, _ = run(ladder.main, "--release", str(self.dir / "none.json"))
        self.assertEqual(code, 1)


class Funnel(Fixture):
    def generation_dir(self, cell, name="gen", flat=False):
        directory = self.dir / name / cell
        (directory / "cpu").mkdir(parents=True)
        source = (HERE.parents[1] / "experiments/one-report-google2019/results/funnel-local/a/cpu/funnel.csv")
        text = source.read_text().replace("\na,", f"\n{cell},")
        target = directory / ("funnel.csv" if flat else "cpu/funnel.csv")
        target.write_text(text)
        funnel_sha = sha256(target.read_bytes()).hexdigest()
        binding = directory / "candidate-binding.json"
        binding.write_text(json.dumps(dict(cell=cell, outputs={"cpu/funnel.csv": funnel_sha})))
        return directory, dict(binding_sha256=sha256(binding.read_bytes()).hexdigest(), funnel_sha256=funnel_sha)

    def generation(self, pins):
        return self.write("generation.json", dict(generation="SYNTHETIC", cells=pins))

    def test_pinned_generation(self):
        dirs, pins = {}, {}
        for cell in "abc":
            dirs[cell], pins[cell] = self.generation_dir(cell)
        gen = self.generation(pins)
        code, out, err = run(funnel.main, "--generation", str(gen), *(f"{c}={d}" for c, d in dirs.items()))
        self.assertEqual(code, 0, err)
        self.assertIn("Input diagnostic & a & b & c", out)
        self.assertIn("funnel generation SYNTHETIC", out)
        self.assertEqual(check_tex.check(out), [])

    def test_refuses_unpinned_or_flat_inputs(self):
        a, pin = self.generation_dir("a")
        gen = self.generation(dict(a=pin))
        (a / "cpu" / "funnel.csv").write_text((a / "cpu" / "funnel.csv").read_text() + "a,extra,1,1,1\n")
        code, out, _ = run(funnel.main, "--generation", str(gen), f"a={a}")
        self.assertEqual((code, out), (funnel.REFUSED, ""))
        flat, pin = self.generation_dir("a", name="flat", flat=True)
        gen = self.generation(dict(a=pin))
        code, out, err = run(funnel.main, "--generation", str(gen), f"a={flat}")
        self.assertEqual(code, funnel.REFUSED)
        self.assertIn("no flat-layout fallback", err)

    def test_refuses_sealed_cells_and_cell_mismatch(self):
        a, pin = self.generation_dir("a")
        gen = self.generation(dict(a=pin, d=pin))
        code, _, _ = run(funnel.main, "--generation", str(gen), f"a={a}", f"d={a}")
        self.assertEqual(code, funnel.REFUSED)
        gen = self.generation(dict(a=pin, b=pin))
        code, _, _ = run(funnel.main, "--generation", str(gen), f"a={a}")
        self.assertEqual(code, funnel.REFUSED)


class DevData(Fixture):
    def inputs(self, resize=True):
        decisions, sidecars, ceiling = (self.dir / n for n in ("dec", "side", "ceil"))
        for d in (decisions, sidecars, ceiling / "b"):
            d.mkdir(parents=True, exist_ok=True)
        for cell, jobs in (("a", 10), ("b", 7)):
            row = dict(contrast=CONTRAST, status="point_criterion_unmet", collections=jobs,
                       per_cell={cell: [0.01, 0, 0, 0]}, point=[0.01, 0, 0, 0], reduction_interval=[0.0, 0.02],
                       upper=[0, 0, 0], lower_harm=[0, 0, 0], totals={cell: dict(baseline_R=100.0)})
            (decisions / f"amended-{cell}.json").write_text(json.dumps(dict(
                contrasts=[row], cells=[cell], draws=10, seed=1, inputs=dict(cpu=dict(sha256="0" * 64)))))
            (sidecars / f"dev-{cell}.json").write_text(json.dumps(dict(
                contrast=CONTRAST, draws=10, seed=1, input=dict(sha256="0" * 64),
                cells={cell: dict(point=[0.01, 0, 0, 0], reduction_interval=[0.0, 0.02], upper=[0, 0, 0],
                                  lower_harm=[0, 0, 0], undefined_draws=0)})))
            menus = {}
            for name in ("S0 (five)", "S1 wide (flat)", "S1xS2 wide"):
                base = dict(saving=0.05, dual_bound=0.06, jobs=jobs, apR=100.0, menu=name, hits_pt=1.0,
                            vol_ratio=1.1, extra_resizes_per_job=0.0)
                menus[name] = dict(base, resize_budget=False)
                if resize:
                    menus[name + " +resize"] = dict(base, resize_budget=True)
            path = ceiling / ("ceilings-wide.json" if cell == "a" else "b/ceilings-wide.json")
            path.write_text(json.dumps(dict(menus=menus)))
        return decisions, sidecars, ceiling

    def test_takes_the_resize_budgeted_solves(self):
        _, ladder_data = dev_data.build(self.dir, *self.inputs())
        self.assertTrue(all(r["menu"].endswith(" +resize") and r["resize_budget"]
                            for c in ladder_data["cells"].values() for r in c["ceiling"]["rungs"]))

    def test_refuses_to_fall_back_to_unbudgeted_solves(self):
        with self.assertRaises(dev_data.Refused):
            dev_data.build(self.dir, *self.inputs(resize=False))


class ReleaseGate(Fixture):
    def manuscript(self, body, generated=None):
        root = self.dir / "ms"
        (root / ".build").mkdir(parents=True)
        (root / "main.tex").write_text("\\newcommand{\\pending}{x}\n\\newcommand{\\todo}[1]{x}\n"
                                       "\\IfFileExists{libertine.sty}{}{}\n\\input{body}\n")
        (root / "body.tex").write_text(body)
        for name, text in (generated or {}).items():
            (root / ".build" / name).write_text(text)
        return root

    def test_clean_manuscript_passes(self):
        root = self.manuscript("Result: 3\\%. % \\pending{} in a comment is fine\n"
                               "\\IfFileExists{.build/cells.tex}{\\input{.build/cells.tex}}{fallback}\n",
                               {"cells.tex": "% sealed\n\\fbox{ok}\n"})
        self.assertEqual(check_release.check(root), [])

    def test_inactive_fallback_branch_is_not_scanned(self):
        body = ("\\IfFileExists{.build/cells.tex}{\\input{.build/cells.tex}}{%\n"
                "\\fbox{\\parbox{1pt}{fallback: \\pending{}}}}\n")
        root = self.manuscript(body, {"cells.tex": "% sealed\n\\fbox{ok}\n"})
        self.assertEqual(check_release.check(root), [])
        (root / ".build" / "cells.tex").unlink()
        problems = "\n".join(check_release.check(root))
        self.assertIn("would typeset its fallback", problems)
        self.assertIn("body.tex:2: unresolved \\pending x1", problems)
        self.assertNotIn("missing input", problems)

    def test_generated_draft_figure_carries_the_placeholder(self):
        body = "\\IfFileExists{.build/cells.tex}{\\input{.build/cells.tex}}{\\PackageError{m}{missing}{}}\n"
        code, out, _ = run(cells.main, "--decisions", str(self.dir / "none.json"), "--sidecar", str(self.dir / "s.json"))
        self.assertEqual(code, 0)
        root = self.manuscript(body, {"cells.tex": out})
        problems = "\n".join(check_release.check(root))
        self.assertIn(".build/cells.tex", problems)
        self.assertIn("unresolved \\pending x1", problems)
        self.assertIn("draft placeholder", problems)

    def test_flags_placeholders_guards_and_draft_figures(self):
        root = self.manuscript("A \\pending{} and \\todo{cite}.\n"
                               "\\IfFileExists{.build/ladder.tex}{\\input{.build/ladder.tex}}{fallback}\n"
                               "\\input{.build/cells.tex}\n",
                               {"cells.tex": "% DRAFT PLACEHOLDER: input missing\n"})
        problems = "\n".join(check_release.check(root))
        for text in ("unresolved \\pending x1, \\todo x1", "would typeset its fallback", "draft placeholder"):
            self.assertIn(text, problems)
        code, _, _ = run(check_release.main, str(root))
        self.assertEqual(code, 1)


class Checker(unittest.TestCase):
    def test_flags_malformed_picture(self):
        bad = r"\begin{picture}(10,10)\put(1,1){\line(7,2){3}}\put(50,1){x}\circle*{0}\foo\end{picture}"
        problems = "\n".join(check_tex.check(bad))
        for text in ("slope (7,2)", "outside picture", "diameter", r"unexpected command \foo"):
            self.assertIn(text, problems)

    def test_flags_unbalanced(self):
        self.assertTrue(check_tex.check(r"\begin{picture}(1,1)\put(0,0){x}"))
        self.assertTrue(check_tex.check(r"\textbf{x"))
        self.assertTrue(check_tex.check(r"\begin{tabular*}{\linewidth}{lr} a & b & c \\ \end{tabular*}"))

    def test_ticks(self):
        self.assertEqual(interval_plot.nice_ticks(-1.27, 10), [-2, 0, 2, 4, 6, 8, 10])
        ticks = interval_plot.nice_ticks(-1.27, 14.95)
        self.assertLessEqual(ticks[0], -1.27)
        self.assertGreaterEqual(ticks[-1], 14.95)
        self.assertTrue(4 <= len(ticks) <= 8)


if __name__ == "__main__":
    unittest.main()
