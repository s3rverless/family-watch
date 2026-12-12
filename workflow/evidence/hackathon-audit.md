# Family Watch hackathon audit

Date: 2026-12-12. Scope: repository implementation and supplied hackathon slides. No official scoring rubric or submission rules were supplied; this is a readiness assessment, not certification of eligibility.

**Verdict: strong fit for Ready for Anything; a convincing core demo, with correctness and fallback gaps to fix before presenting.**

## Fit to the prompt

The track asks for up-to-date local information about weather, disasters, outages, road closures, and where to get help. Family Watch focuses that broad problem on relatives who cannot readily use English-language alerts or apps. A family organizer supplies a city and language; Tavily searches for hazards; Claude assesses relevance and writes a translated message; Twilio calls; pressing 2 updates the organizer's dashboard. That is a coherent, differentiated response to the track. The slides list problem areas, not an explicit requirement to implement every area.

Both Claude and Tavily have real backend integrations, not just branding. The slides explicitly mention using both for the open lane; this project also uses both in the selected track. This audit did not make new live provider requests. Existing tracker evidence records a successful Tavily/Claude replay and a Spanish phone call with a received keypress.

| Area | Assessment |
| --- | --- |
| Local relevance | City-specific California searches and Orange County historical replay |
| Hazard coverage | Search queries cover fire, smoke, power, roads, heat, and flooding; not independently validated across hazards |
| Accessible delivery | Voice call, five configured languages, repeat and safe-confirmation menu |
| Actionability | Generated guidance with linked sources; no dedicated verified local-help directory |
| Freshness | Manual checks; no background monitoring scheduler |
| Demo | Historical replay and clearly labeled browser mock available; cold offline backend fallback missing |
| Language evidence | Spanish live verification recorded; other four languages not established by this audit |

## Findings, prioritized

### 1. High: an old safe confirmation appears beside a new alert

`src/family_watch/app.py:205` replaces the alert but retains the previous call. `web/app.js:187` and `:219` display safe whenever that call has `safe=true`, without comparing its `alert_id` with the current alert. Reproduced with a mocked new live check: new alert ID, old safe call, safe remains true. This can also carry a replay confirmation into a live check.

Fix: scope confirmation to the alert or incident and show its timestamp. A new unacknowledged alert must not inherit the old confirmation. Prefer “Confirmed safe at …” to an unqualified assertion of current safety.

### 2. High for demo reliability: no guaranteed offline replay fixture

`src/family_watch/scenarios.py` contains scenario metadata, not the saved fixture promised by R006. `app.py:156–167` only falls back to a previously successful runtime cache. A clean state plus simulated search failure raises SearchError. The enclosing 90-second timeout also bypasses this fallback.

Fix: ship a deterministic, labeled replay fixture and expose an explicit fixture mode. Keep `?mock=1` as a visibly simulated UI backup; its calls and confirmations are simulated, so it does not demonstrate provider integration.

### 3. High outside the accepted demo arrangement: webhook verification fails open

`app.py:305` rejects invalid signatures only when `FW_STRICT_SIGNATURE=1`. An unsigned request with a valid call ID returned HTTP 200 and set safe=true in an isolated test. Public webhook routes are intentionally reachable through the tunnel. Exploitation requires knowing or discovering a call ID; this is not proof of unrestricted disclosure of all calls.

DECISIONS D003 explicitly records acceptance of this exposure for the demo. Preserve that context: this is a known compromise, not an undisclosed change. Before broader use, enforce verification and resolve the actual callback/signature mismatch. The selftest checks rejection only after forcing strict mode, so its success does not establish secure defaults.

### 4. Medium: cached replay can speak another relative's name

`app.py:156` keys cache entries by scenario, city, and language, while generated messages include a name and relation. On fallback only alert metadata is replaced. Reproduced: a different recipient received the original cached salutation.

Fix: cache source evidence and regenerate recipient text, or include recipient identity and relevant profile fields in the message cache key.

### 5. Medium: incomplete search can look like a complete all-clear

`search.py:57` raises only if both searches fail. One failed hazard query is silently discarded. The surviving results can produce `clear`, rendered as “All clear” at `web/app.js:107`. A completely failed check also updates the global last-check timestamp while retaining earlier alerts (`app.py:226`). Sources retain title and URL but not publication dates in the stored alert.

Fix: distinguish complete, partial, and failed checks; display each alert's successful assessment time. Use “No current alerts found” for absence of retrieved evidence. Surface source dates and prioritize official local sources. These are source-code findings, not a live measurement of search quality.

### 6. Medium: call rules are inconsistently enforced

`app.py:273` does not enforce the dashboard-only channel or reject an already active call, although the UI disables those actions. A direct request for a dashboard-only person returned HTTP 200 with the provider mocked. Also, the 30-minute suppression at `app.py:171` applies to any recent call, including failed calls and replay calls, and can suppress a later live alert.

Fix: enforce channel and active-call rules server-side, and scope suppression to incident/scenario and meaningful delivery state.

### 7. Product claim: monitoring is currently manual

The headline says calls happen “when danger is near,” but only POST /api/check starts detection. The two-second browser polling refreshes state; it does not search for hazards. Background checking is explicitly optional in the architecture.

For the demo, say “Run a local hazard check; urgent results trigger a call.” Add a scheduler only if presenting the product as continuous monitoring.

## Verification and limits

- Ran `.venv/bin/python -m family_watch.selftest`: 13 checks passed.
- Ran isolated temporary-state probes with provider calls mocked: reproduced findings 1, 2, 3, 4, and the dashboard-only API bypass in finding 6.
- Read backend, frontend, architecture, tracker, handoff, and recorded decisions.
- No real phone calls, new paid provider requests, changes to application code, or changes to existing family data.
- No rendered-browser inspection or fresh end-to-end rehearsal in this audit. Responsive CSS and accessibility affordances exist, but visual quality and browser interaction remain unverified here.
- T005 replay fixture and T008 rehearsal are still backlog; T006 language verification is incomplete. T007's recorded first review pass does not establish complete demo readiness.

## Hackathon finish plan

1. Fix stale safe status and ship a deterministic replay fallback; fix recipient-specific caching alongside it.
2. Rehearse one Spanish recipient end-to-end: historical replay, sources, native message, actual call, press 2, dashboard confirmation. Keep the historical/test labeling visible and audible.
3. Save a short recording and rehearse the labeled mock fallback. Verify any additional language you intend to demonstrate.
4. Make freshness and manual-check scope clear. Avoid adding unrelated features before the core demonstration is reliable.

Suggested pitch: “Emergency information is often online and in English. Family Watch uses Tavily to find local hazard reports and Claude to turn them into a short call in your relative's language. They need no app: answer the phone, hear the update, and press 2 to tell family they are safe.”

Suggested demo: introduce one relative and city; run the explicitly historical Airport Fire replay; show the sources and bilingual message; let the phone ring; press 2; show the confirmation. Explain that the current prototype starts checks manually. This demonstrates the project's distinctive value more clearly than a broad tour of every hazard category.
