# Project facts and execution settings

- Purpose: see CLAUDE.md. Approved architecture: `architecture/architecture.md` (2026-12-12).
- Stack observed: Python 3.14.7 + uv 0.12.6; fastapi 0.168.0, anthropic 2.20.0, twilio 9.14.0, tavily-python (pyproject.toml, uv.lock). cloudflared via Homebrew.
- Not installed: Node/npm (frontend is plain static files, no build), ngrok, `ant` CLI.
- Code: backend `src/family_watch/`, frontend `web/`, state `data/state.json`.

## Commands

| Purpose | Command (cwd = project root) | Notes | Setup check |
| --- | --- | --- | --- |
| Setup | `uv sync` | needs network | observed OK |
| Run (demo) | `uv run family-watch` | app plus tunnel in one command, no reload | observed OK 2026-12-12 |
| Run (dev) | `uv run uvicorn family_watch.app:app --reload --port 8000 --reload-dir src` | reads `.env` each request | observed OK |
| Tunnel | `uv run python -m family_watch.tunnel` | starts cloudflared, writes data/public_url.txt (D001) | observed OK: reachable via public DNS |
| Targeted tests | `uv run python -m family_watch.selftest` | offline: people, TwiML, signed webhooks, digit 2 | observed: 37 passed 2026-12-12 |
| Static checks | `uv run python -m compileall -q src` | | unrun |
| User flow | open http://localhost:8000, add person, Replay Airport Fire, Call now, press 2 | live Tavily, Claude, Twilio | unrun |

Environment: ANTHROPIC_API_KEY, TAVILY_API_KEY, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER, PUBLIC_URL (see `.env.example`).

## Agent/runtime settings

- Lead: Claude Code on Opus (claude-opus-5-5). Implementers: Codex CLI 0.163.0 (logged in via ChatGPT) for `web/`; orchestrator for backend.
- Reviewer: fresh Claude `workflow-reviewer` subagent (opus), plus a Codex cross-review when time allows.
- Max 2 concurrent implementation workers; disjoint paths (`web/` vs `src/`).
- Authorization: local edits and checks proceed; no commits, pushes or deploys without the human. Live calls only to numbers the human entered.

## Completion and review policy

Task DONE = acceptance criteria met, its checks run and passing, no blocking review finding.
Step 4 runs one fresh review of the integrated code (correctness + security of webhooks and secrets).
