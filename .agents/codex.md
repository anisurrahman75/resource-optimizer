# Working with Codex

Codex is this project's research partner, not just a code checker. The user has no research background, so the
research decisions are made with Codex. The machine is already logged in to Codex, so use it directly. Never switch
Codex accounts.

## What to decide with Codex

- **Algorithm design:** the paper's method (the policy selector, baselines, update rules), and any change to it.
- **Evaluation:** metrics, margins, data splits, comparisons, and what counts as a win.
- **Plans:** experiments, tuning, data acquisition and storage plans, and the order of the work.
- **Results:** what a result means, whether it holds up, and what to try next.
- **The paper:** the research question, how claims are framed, scope (CPU, memory, timeframes), and threats to
  validity.
- **Large or risky changes:** discuss the plan before building it, then let Codex check what was built.

Do not take Codex's word as final. Check its claims against the data and code. If you disagree, argue it out in
the same session. Since 2026-12-13 the research is autonomous: the agent decides and executes. While Codex has quota it
gets every review, design and planning task (maintainer, 2026-12-14), including the freeze, unsealing d–h, claims,
venue and large risky changes. Bring the user only
machine limits, spending, author details and the submission under their name.

## How

- **Model:** GPT-6.2-Sol at medium effort (`-m gpt-6.2-sol -c model_reasoning_effort="medium"`). Change it only on
  the user's say-so.
- **Always the same session.** Continue the project session so Codex keeps the context of every earlier decision.
  Never start a new one. The session is `01a2535d-9227-7941-b05a-9d74e4ed5b5c`:

  ```bash
  codex exec resume -m gpt-6.2-sol -c model_reasoning_effort='"medium"' -c sandbox_mode='"read-only"' \
    01a2535d-9227-7941-b05a-9d74e4ed5b5c - < .state/codex/NAME.md > .state/codex/NAME.out 2>&1
  ```

  Check that the `session id:` line in the output matches. Send one message at a time. If the user ever replaces
  the session, update the id here.
- **Read-only:** Codex advises and we act. Make the changes yourself in `worktrees/research-dev`.
- **Messages:** keep each message in `.state/codex/NAME.md` and the answer in `NAME.out`. Give the context Codex
  needs, the question or options, the evidence (files, numbers, commits) and what you lean towards and why. Ask
  for a clear recommendation.
- **Long questions** run as a restart-proof job: `.state/jobs/codex-NAME.env` with
  `STEPS=('$S/codex/ask.sh NAME')`, then `systemctl --user enable --now research@codex-NAME`.
- **Usage limit:** if Codex says the limit is reached, wait for the reset time it gives and retry.
- **Record:** log each discussion and its outcome in `.state/TODO.md`. Record accepted decisions in
  `memory/decisions.md`. Record method changes in the paper algorithm plan.

## When Codex is unavailable

Low-risk work may continue. Decisions about the paper's method, evaluation or claims wait for Codex. For an urgent
check, an independent Claude agent can give an interim opinion: give it the material, not your conclusions. Mark
that opinion interim in `.state/TODO.md`, and take it to Codex when the quota returns. Nothing irreversible may rest
on an interim opinion: deleting data, the freeze, unsealing d–h, or a confirmatory run.
