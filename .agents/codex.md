# Working with Codex

Codex is this project's second opinion. The machine is already logged in to Codex, so use it directly. Never
switch Codex accounts.

## When to consult Codex

- **Design:** algorithm design, method or evaluation changes, and any plan for a large or risky change. Discuss
  the plan with Codex before writing the code.
- **Review:** every step before it runs, and every fix after a review, until Codex reports no findings. The rules
  are under **Review guidelines** in [AGENTS.md](../AGENTS.md).

## How

- **Model:** GPT-6.2-Sol at medium effort (`-m gpt-6.2-sol -c model_reasoning_effort="medium"`). Change it only on
  the user's say-so.
- **Always the same session.** Resume the project session so Codex keeps the context of earlier designs and
  reviews. Never start a new one. The session is `01a2535d-9227-7941-b05a-9d74e4ed5b5c`:

  ```bash
  codex exec resume -m gpt-6.2-sol -c model_reasoning_effort='"medium"' -c sandbox_mode='"read-only"' \
    01a2535d-9227-7941-b05a-9d74e4ed5b5c - < .state/codex/NAME.md > .state/codex/NAME.out 2>&1
  ```

  Check that the `session id:` line in the output matches. Send one message at a time. If the user ever replaces
  the session, update the id here.
- **Read-only:** design discussions and reviews use a read-only sandbox. Codex advises. Make the changes yourself
  in `worktrees/research-dev`.
- **Requests:** keep each request in `.state/codex/NAME.md` and the answer in `NAME.out`. Say what changed and why.
  Name the files and the commits or saved copies (`*.v1`, `*.v2`) to diff against. Say what must not be touched,
  such as running jobs. Ask for findings that cite `file:line`, or "no findings". For a follow-up round
  (`NAME2`, `NAME3`), list each earlier finding and its fix.
- **Long requests** run as a restart-proof job: `.state/jobs/codex-NAME.env` with `STEPS=('$S/codex/ask.sh NAME')`,
  then `systemctl --user enable --now research@codex-NAME`.
- **Usage limit:** if Codex says the limit is reached, wait for the reset time it gives and retry.
- **Record:** log each round and its outcome in `.state/TODO.md`. Record accepted design decisions in
  `memory/decisions.md`.

## When Codex is unavailable

Work may continue on an interim review. An independent Claude reviewer (a fresh agent) gets the code and the
request, not the implementer's conclusions. Mark that review interim in `.state/TODO.md`, and send it to Codex
when the quota returns. Nothing irreversible may rest on an interim review alone: deleting data, the freeze,
unsealing d–h, or a confirmatory run.
