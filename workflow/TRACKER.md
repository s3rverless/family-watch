# Work tracker

Sole task-status authority; only the orchestrator updates it.
States: BACKLOG, READY, ACTIVE, REVIEW, BLOCKED, DONE.

## Steps

| Step | Outcome | Tasks | Depends on |
| --- | --- | --- | --- |
| 1 Baseline | App runs, keys loaded, page served | T001 | none |
| 2 One flow | One person: Tavily -> Claude -> call to a verified phone; UI on the contract | T002, T003, T004 | T001 |
| 3 Expand | Keypress Safe via tunnel, 5 languages, replay, polish | T005, T006 | T002-T004 |
| 4 Review | Fresh review, fixes | T007 | Step 3 |
| 5 Demo | Rehearsed run, backup video | T008 | T007 |

## Tasks

### T001 Baseline (R001 partial)
- State: DONE. Evidence 2026-12-12: `uv run uvicorn family_watch.app:app --reload --port 8000` serves / (200) and /api/state; `uv run python -m compileall -q src` clean.
- Owner: orchestrator. Paths: pyproject, src/family_watch/{config,store,app}.py, .env.example
- Acceptance: `uv run uvicorn ...` serves `/api/state` and `web/index.html`.

### T002 Search + brain (R002, R003, R006)
- State: REVIEW. Evidence 2026-12-12 live: replay for Rancho Santa Margarita (es): Tavily 12 results/4.7 s, Claude 12.2 s, level act, 3 cited sources, Spanish message ends with 911. Owner: orchestrator. Paths: src/family_watch/{search,brain,scenarios}.py
- Acceptance: `/api/check` with replay returns an act-level Spanish alert with sources; live check returns valid levels.

### T003 Phone (R004, R005, R008)
- State: DONE. Evidence 2026-12-12 live: call to the human's verified phone, Spanish Polly.Lupe-Neural voice heard, Digits='2' received, thanks played, dashboard safe=true. Trial-account changes in D003.
- Acceptance: verified phone rings, hears the message in the chosen language; digit 2 sets safe=true in /api/state.

### T004 Frontend (R001, R007)
- State: REVIEW. Evidence: Codex report workflow/evidence/T004-codex-report.md (offline JS checks passed; browser not verified). Orchestrator checked field names vs contract: match. Integration fix D002. Owner: Codex CLI. Paths: web/ only.
- Acceptance: works against the contract; add/remove person, Check now, Replay, Call now, detail view, voice preview, 2 s polling, clear disabled states and errors.

### T005 Replay fixture + selftest (R006)
- State: BACKLOG. Owner: orchestrator. Paths: src/family_watch/{scenarios,selftest}.py

### T006 Voices verified per language (R008)
- State: ACTIVE. es verified live (Polly.Lupe-Neural). vi (Google.vi-VN-Wavenet-A), ko, zh, en not yet called. Owner: orchestrator. Evidence: one test call per language.

### T007 Review
- State: DONE (first pass). Reviewer found 8 issues (3 high); all fixed: replay announces a test, fixed keypress menu, tunnel serves only /twilio/*, removed-person guard, 60 s Claude timeout + 90 s per person, act needs a source, strip non-911 numbers, stale-URL polling, replay cache by city+language. selftest 13/13. Owner: workflow-reviewer subagent.

### T008 Demo rehearsal
- State: BACKLOG. Owner: human + orchestrator.

## Optional backlog
SMS channel; 15-minute auto-check; call-back Q&A.

### T009 MVP upgrade, backend (MVP-UPGRADE.md phases 0 to 4)
- State: REVIEW. Evidence 2026-12-12: selftest 37/37; live replay 13.2 s (María act, Tuấn and Jin watch);
  repeat replay 1.0 s (messages kept); live check 18 s with the official-source query (NWS wind advisory);
  dashboard question answered in 3.9 s; health lights all green through `uv run family-watch`.
- Open: no real phone call placed since the rebuild. Owner: orchestrator. Paths: src/family_watch/.

### T010 MVP upgrade, frontend
- State: REVIEW. Evidence: worker report (mock mode, click flows, 390 px) plus headless screenshots of the
  real app at 1440 px in video/shots/. Owner: frontend worker. Paths: web/.

### T011 Submission
- State: ACTIVE. README, SUBMISSION.md, video pipeline (video/), demo video built (99.9 s, ElevenLabs voice).
- Open: human creates the GitHub repo, uploads the video, fills LinkedIn, submits the form.
