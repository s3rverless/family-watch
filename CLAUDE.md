# Project operating instructions

Family Watch phones non-English-speaking, non-tech family members in their own language when a
local emergency (fire, smoke, outage, road closure, heat) hits near them. Hackathon build, 4 hours.

## Read and resume

Paths are project-root relative. At session start read `workflow/PROJECT.md`, `workflow/HANDOFF.md`
and the relevant part of `workflow/TRACKER.md`. Read only the needed sections of
`architecture/architecture.md`. Check `git status` before editing.

The main conversation is the orchestrator. Workers (Claude subagents or Codex CLI) follow their
brief and edit only their owned paths. Only the orchestrator writes TRACKER, HANDOFF, DECISIONS
and integrates worker output.

## Sources of truth

- Architecture: intended behavior, data shapes and HTTP contract (`architecture/architecture.md`).
- PROJECT: commands, capabilities, preferences. TRACKER: task state and evidence.
- HANDOFF: short resume pointer. DECISIONS: changes after approval.

## Execution loop

1. Read the task and its acceptance checks; claim it in TRACKER.
2. Implement the smallest coherent change in owned paths; preserve unrelated work.
3. Integrate, run the acceptance checks on the combined result, run the review in PROJECT.
4. Record commands and outcomes in TRACKER; DONE only when checks pass.
5. Before stopping, update HANDOFF with one concrete next action.

## Invariants

- Secrets live only in `.env` (gitignored). Never print, log or commit them.
- The call message repeats only what sources say; it never invents distances, routes or orders, and ends with 911.
- Twilio trial can call only verified numbers; never call a number the human didn't enter.
- Frontend talks to the backend only through the HTTP contract in the architecture.
- No commits or pushes unless the human asks.
