BUILD := manuscript/.build
EXP := ../experiments/one-report-google2019
RESULTS := $(EXP)/results
PY := python3 -B

# Sources outside this checkout (untracked development outputs; the reacquired cell-c funnel).
REPO := $(abspath $(shell git rev-parse --git-common-dir 2>/dev/null)/..)

# CPU planning funnels: one pinned evidence generation (figures/data/funnel-generation.json pins each
# cell's candidate-binding.json and cpu/funnel.csv digests); each cell's generation directory is given
# explicitly. No flat-layout fallback. Cell c's reacquired CPU funnel lives in the main checkout
# (untracked there). TODO(d-h): pin the regenerated d-h funnels, add FUNNEL_DIR_d..h and pass
# --allow-sealed to funnel.py.
FUNNEL_GENERATION ?= figures/data/funnel-generation.json
FUNNEL_DIR_a ?= $(RESULTS)/funnel-local/a
FUNNEL_DIR_b ?= $(RESULTS)/funnel-local/b
FUNNEL_DIR_c ?= $(REPO)/experiments/one-report-google2019/results/funnel-local/c
FUNNEL_CELLS := a b c
FUNNEL_INPUTS := $(foreach c,$(FUNNEL_CELLS),$(c)=$(abspath $(FUNNEL_DIR_$(c))))

# Confirmation inputs: the amended decision record and its per-cell interval sidecar.
CONFIRMATION ?= $(RESULTS)/confirmation
DECISIONS ?= $(CONFIRMATION)/decisions.json
# The sidecar is written beside, not inside, the sealed confirmation directory.
SIDECAR ?= $(RESULTS)/confirmation-figures/cell-intervals.json
LEDGER ?= $(CONFIRMATION)/cpu/ledger.ndjson

# Development figure inputs (tracked copies; see figures/dev_data.py).
DEV_CELLS := figures/data/dev-cells.json
LADDER := figures/data/dev-ladder.json

# RELEASE=1 makes every missing or mismatched figure input fatal; the default draft build
# renders marked placeholders for missing inputs instead.
RELEASE ?=
RELEASE_FLAG := $(if $(RELEASE),--release,)

# Sources of the development data (untracked; only needed for `make dev-data`).
DEV_DECISIONS ?= $(REPO)/experiments/one-report-google2019/results/cpu/amend-sole-ab
DEV_SIDECARS ?= $(REPO)/.state/analysis/cell-intervals
CEILING ?= $(REPO)/.state/analysis/gapdecomp/ceiling

.PHONY: help manuscript pdf release check-release funnel figures figures-dev check-tex test dev-data sidecar FORCE
help:
	@echo "make manuscript   draft PDF (placeholders for missing confirmation inputs)"
	@echo "make release      release figures, placeholder check, PDF: any missing, unsealed or pending input fails"
	@echo 'make check-release  fail on \pending, \todo, unmet .build guards, or draft/dev figures'
	@echo "make figures      cells.tex (confirmation) and ladder.tex into $(BUILD), then check them"
	@echo "make figures-dev  cells.tex from development cells a and b, and ladder.tex"
	@echo "make funnel       per-cell CPU funnel table (cells $(FUNNEL_CELLS))"
	@echo "make check-tex    static checks of the generated TeX (LaTeX need not be installed)"
	@echo "make test         figure-script tests"
	@echo "make sidecar      per-cell interval sidecar from the confirmation ledger (minutes)"
	@echo "make dev-data     refresh figures/data/*.json from the untracked development outputs"

manuscript: funnel figures pdf

pdf:
	@cd manuscript && export BIBINPUTS="$(CURDIR):$$BIBINPUTS:" && \
	if command -v latexmk >/dev/null 2>&1; then \
		latexmk -pdf -halt-on-error -interaction=nonstopmode -outdir=.build main.tex; \
	else \
		pdflatex -halt-on-error -output-directory=.build main.tex && \
		(cd .build && bibtex main) && \
		pdflatex -halt-on-error -output-directory=.build main.tex && \
		pdflatex -halt-on-error -output-directory=.build main.tex; \
	fi
	@! grep -Ei '(reference|citation).*undefined|undefined (references|citations)' $(BUILD)/main.log

# Release: figures in release mode (missing inputs, a cohort other than d-h, or a decision record that does not
# match the sealed confirmation fail), then the placeholder gate, then the PDF.
release:
	$(MAKE) RELEASE=1 funnel figures
	$(PY) figures/check_release.py manuscript
	$(MAKE) RELEASE=1 pdf

check-release:
	$(PY) figures/check_release.py manuscript

funnel: $(BUILD)/funnel.tex
figures: $(BUILD)/cells.tex $(BUILD)/ladder.tex
	$(PY) figures/check_tex.py $^

$(BUILD):
	mkdir -p $@

$(BUILD)/funnel.tex: figures/funnel.py $(FUNNEL_GENERATION) FORCE | $(BUILD)
	$(PY) $< --generation $(FUNNEL_GENERATION) $(FUNNEL_INPUTS) > $@.tmp && $(PY) figures/check_tex.py $@.tmp \
		|| { rm -f $@.tmp; exit 1; }
	mv $@.tmp $@

# Always rerun: the inputs may appear, disappear or change cohort between builds.
$(BUILD)/cells.tex: figures/cells.py figures/interval_plot.py FORCE | $(BUILD)
	cd figures && $(PY) cells.py $(RELEASE_FLAG) --decisions "$(abspath $(DECISIONS))" --sidecar "$(abspath $(SIDECAR))" > ../$@.tmp \
		|| { rm -f ../$@.tmp; exit 1; }
	mv $@.tmp $@

$(BUILD)/ladder.tex: figures/ladder.py figures/interval_plot.py FORCE | $(BUILD)
	cd figures && $(PY) ladder.py $(RELEASE_FLAG) "$(abspath $(LADDER))" > ../$@.tmp || { rm -f ../$@.tmp; exit 1; }
	mv $@.tmp $@

# Development versions of the per-cell figure (cells a and b); overwrites cells.tex, so a later
# `make figures` or `make release` renders the confirmation version again.
figures-dev: $(BUILD)/ladder.tex | $(BUILD)
	cd figures && $(PY) cells.py --dev "$(abspath $(DEV_CELLS))" > ../$(BUILD)/cells.tex.tmp \
		|| { rm -f ../$(BUILD)/cells.tex.tmp; exit 1; }
	mv $(BUILD)/cells.tex.tmp $(BUILD)/cells.tex
	$(PY) figures/check_tex.py $(BUILD)/cells.tex $(BUILD)/ladder.tex

check-tex:
	$(PY) figures/check_tex.py $(wildcard $(BUILD)/*.tex)

test:
	cd figures && $(PY) -m unittest -v test_figures

# Descriptive per-cell intervals for the confirmation figure. Run once after the confirmation's
# decision record exists; ONE_REPORT_WORKERS sets the bootstrap processes.
sidecar:
	test -f "$(DECISIONS)" && test -f "$(LEDGER)"
	mkdir -p "$(dir $(SIDECAR))"
	cd $(EXP) && ONE_REPORT_WORKERS=$${ONE_REPORT_WORKERS:-4} $(PY) analysis/cell_intervals.py \
		--cpu "$(abspath $(LEDGER))" --decisions "$(abspath $(DECISIONS))" --out "$(abspath $(SIDECAR))"

dev-data:
	$(PY) figures/dev_data.py --root "$(REPO)" --decisions-dir "$(DEV_DECISIONS)" \
		--sidecar-dir "$(DEV_SIDECARS)" --ceiling-dir "$(CEILING)" --out-dir figures/data
