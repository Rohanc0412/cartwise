# AGENTS.md — Cartwise

E-commerce store. storefront/ (Next.js), commerce-api/ (FastAPI: catalog, cart, inventory,
orders), search-api/ (FastAPI: search, recs, Q&A), pipelines/ (data and ML).
Each folder has its own AGENTS.md with its rules.

## Environment
- Native Windows, Command Prompt, no WSL. Commands in docs and Makefile must work in cmd.exe.
- Scripts in Python only; no .sh or .ps1. Run everything through `make`; add a recipe for new commands.

## Git
- NEVER git commit, git push, or rewrite history. Allowed: status, diff, log, switch -c, stash.

## Scope
- Do only the step in the prompt. Touch only files it names or clearly needs; otherwise stop and ask.
- No new dependency without one line on why.
- Read docs only when the step needs them: docs/agents/architecture.md (services, ports,
  data flow), docs/decisions/ (design decisions).

## Done
- `make check` and the step's Verify commands pass; paste the real output.
- Run `make check` as one plain command (no -j) before reporting; paste its output.
- New behavior has tests; bug fixes start with a failing test.
- Summary: files changed, decisions made, anything not done.
- Keep HANDOFF.md (gitignored) current as you work: step ID, done, left, decisions, next command.
  If HANDOFF.md exists when you start, read it first and continue from it.
- Never write real secrets; update .env.example.