# Reviews

Every step of this research is reviewed by Codex before it runs. Review rules live under **Review guidelines** in
[AGENTS.md](../AGENTS.md), and Codex's own code review reads that section. This page covers running a review.

## Model

Codex runs **GPT-6.2-Sol at medium effort** (`gpt-6.2-sol`, set in `codex.env`). Change it only on the user's say-so.
Every Codex script reads that file, so change it there and nowhere else.

## Running a review

1. Write the request to `.state/codex/NAME.md`. Say what changed and why. Name the files and the commits or saved
   copies (`*.v1`, `*.v2`) to diff against. Say what must not be touched, such as running jobs. Ask for findings
   that cite `file:line`, or "no findings".
2. Run `.agents/codex-review.sh NAME`. For a long review, use a restart-proof job: `.state/jobs/codex-NAME.env`
   with `STEPS=('$S/codex/ask.sh NAME')`, then `systemctl --user enable --now research@codex-NAME`. The review is
   read-only. Over the usage limit, it waits and retries. Never switch Codex accounts.
3. Read `.state/codex/NAME.out`. Fix each finding in `worktrees/research-dev`, or answer it with a reason.
4. Request the next round as `NAME2`, `NAME3` and so on, listing each earlier finding and its fix. Repeat until
   Codex reports no findings, then promote with `.state/jobs/promote.sh`.
5. Log the round and its outcome in `.state/TODO.md`. Record accepted design decisions in `memory/decisions.md`.

## When Codex is unavailable

If the quota runs out, work may continue on an interim review. An independent Claude reviewer (a fresh agent) gets
the code and the request, not the implementer's conclusions. Mark that review interim in `.state/TODO.md` and
queue the Codex review for when the quota returns. Nothing irreversible may rest on an interim review alone:
deleting data, the freeze, unsealing d–h, or a confirmatory run.
