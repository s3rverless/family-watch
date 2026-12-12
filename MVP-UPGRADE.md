# Family Watch: MVP upgrade plan

Written 2026-12-12 at 11:35 PT from a full read of the code, the first build session, and
`workflow/evidence/hackathon-audit.md`. Every "today" claim was checked against the files at that time.

**How to use this file.** Hand it to the build session: "Read MVP-UPGRADE.md and build it in order."
The phases are ordered so the app is demo-ready at the end of each one. Set T = the submission
deadline. Stop feature work at T minus 40 minutes and go to Phase 5, wherever you are.

## 0. Status: built 2026-12-12

Phases 0 to 4 are built and pass `uv run python -m family_watch.selftest` (37 offline checks). Verified live
against Tavily and Claude: replay (13 s first run, 1 s when the articles are unchanged), live check (found a
real Weather Service wind advisory through the official-source search), and a dashboard question (4 s).
**Not yet re-verified after the rebuild: a real phone call with key presses.** Do that in rehearsal.

Where the build differs from the plan below:
- Questions live at the top level of `/api/state` as `questions[person_id]`, not on the call.
- `config.calls_blocked` carries the reason calls are off; `status.reason` feeds the "needs you" bar.
- Automatic live calls: none for 6 hours after the person picked up, and none for 30 minutes after an
  attempt nobody answered. Replays are never limited.
- Item 1.9 keeps dates by recognising date shapes, since a date has more than 7 digits.
- A `PUBLIC_URL` typed into `.env` is used only after a round trip through it reaches this app.
- A call is "lost" after 5 minutes without any word from Twilio, not 5 minutes after it started.
- The fixed phrases for Vietnamese, Korean and Chinese still need a native speaker's check.

## 1. Where it stands

The core loop was proven live in the first session: add a person, Tavily search, Claude assessment,
Spanish call through Twilio, press 2, dashboard shows SAFE. The selftest passes 13 offline checks.

What is broken or misleading right now:

| # | Problem | Where |
| --- | --- | --- |
| A | **The server and the tunnel are not running.** They died with the first session. `data/public_url.txt` still holds the dead tunnel address (written 10:37, now answers 530) and `.env` also has a `PUBLIC_URL`. A call placed now would most likely connect, play Twilio's "application error" message, and show "Call ended". | `tunnel.py:37-41`, `config.py:117-124` |
| B | Demo data is wrong. María is set to English. "Andy / Irvine, California." shows SAFE from a call about a different alert. "Jogn / Dover,NJ." is searched as "Dover,NJ. California". | `data/state.json` |
| C | SAFE outlives the alert. A new check replaces the alert but the old "pressed 2" still shows. | `app.py:205`, `web/app.js:187`, `:219` |
| D | A call that ends without key 2 just reads "Call ended". No answer, voicemail and hang-ups look the same, and nothing tells the organizer to act. | `web/app.js:116` |
| E | Replay needs live Tavily and Claude. The fallback is a cache that exists only after a successful run, is skipped on a timeout, and can greet the wrong person. | `app.py:156-167`, `:192` |
| F | If one of the two searches fails, the result can still read "All clear". If every person fails, "Last check" still moves forward. | `search.py:57-59`, `app.py:226` |
| G | Call status updates only while the page is open, because polling lives inside `GET /api/state`. A call whose status never arrives stays "Calling..." and blocks Call now forever. | `app.py:83-104` |
| H | Any key other than 2 replays the message with no limit. | `app.py:341-342` |
| I | "Call now" works on a Dashboard-only person and during an active call if you skip the page. | `app.py:272-288` |
| J | Anyone who learns a call id can mark that person safe. Ids are 32 bits and signature checks are off by default (accepted for the demo in D003). | `store.py:20`, `app.py:305` |
| K | Nothing checks on its own. "Calls when danger is near" is true only when someone presses Check now. | whole app |

## 2. What done looks like

A stranger can run one command, add their grandmother, and trust what the screen says.

1. **One honest status per person.** The card says exactly one of: not checked, no alerts found,
   watch, act now, calling, on the call, safe, needs help, did not confirm, no answer, check failed.
   Each carries a time. No status survives the alert it belonged to.
2. **Every call ends in an outcome.** Safe (key 2), needs help (key 3), or "needs you" for the
   organizer after a retry, with a one-tap link to phone the person.
3. **You can see it work.** While a check runs, each card shows the step it is on. Afterwards the
   detail panel keeps the trail: what Tavily searched, how many articles, which ones Claude cited,
   when the phone rang, which key was pressed.
4. **The demo cannot be taken down by Wi-Fi.** Replay works with Tavily down, and after one
   rehearsal run it works with Claude down too. The page says so when it used a saved copy.
5. **It tells you before a call fails.** Four health lights: Claude, Tavily, Twilio, tunnel.
6. **It watches on its own** without phoning anyone twice about the same thing.

## 3. Build order and cut rules

| Phase | Outcome | Estimate | If time is short |
| --- | --- | --- | --- |
| 0 | Back to green: running, health lights, clean demo data | 10 min | Never skip |
| 1 | Never wrong: fixes C, E, F, H, I, J and input cleanup | 35 min | Never skip |
| 2 | Close the loop and show the work: outcomes, retry, timeline | 45 min | Drop 2.5 first, then 2.4 |
| 3 | Watches on its own, cheaply | 20 min | Drop whole phase; say "manual check" in the pitch |
| 4 | Stretch: ask a question during the call | 45 min | Start only if Phases 0-2 pass with 75+ min left before T minus 40 |
| 5 | Rehearse, record, README | 40 min, protected | Never skip |

Two lanes can run in parallel because their paths are disjoint, as in the first session:
**backend** (`src/family_watch/`, orchestrator) and **frontend** (`web/`, Codex or a
`workflow-implementer` subagent). Section 9 is the contract both build against. Give the frontend
lane sections 2, 9 and the "Frontend" list in section 10.

Before Phase 1, make a rollback point. The repo has no commits and CLAUDE.md forbids committing
without the human, so ask Miguel for one baseline commit, or copy the folder.

After every phase: `uv run python -m family_watch.selftest`, then one real replay call. Do not
start the next phase on a red result.

## 4. Phase 0: back to green

**0.1 Restart.** `uv run uvicorn family_watch.app:app --reload --port 8000 --reload-dir src` and
`uv run python -m family_watch.tunnel`. Blank `PUBLIC_URL` in `.env` (ask Miguel to do it; do not
read or print `.env`) so the tunnel file is the only source.

**0.2 Tunnel heartbeat.** The stale file exists because the tunnel was killed, and `finally` does
not run on SIGTERM or SIGKILL.
- `tunnel.py`: handle SIGTERM so cleanup runs. A daemon thread rewrites `data/public_url.txt`
  every 10 s while cloudflared is alive.
- `config.public_url()`: ignore the file when it is older than 30 s.
- Do not test the tunnel by fetching its address from this laptop. In the first session the
  venue's DNS could not resolve the new hostname while Twilio reached it fine, so that check
  would report a false failure.

**0.3 Health.** Add `health` to `/api/state`, computed at most every 30 s:

| Light | Green when | Red text |
| --- | --- | --- |
| Claude | `client.models.retrieve(MODEL)` succeeds | "Claude key rejected" or "Claude unreachable" |
| Tavily | key present and the last search did not fail on auth or quota | "Tavily key missing" or "Tavily quota used up" |
| Twilio | account fetch succeeds; From number set | Twilio's message; note "Trial: verified numbers only" |
| Tunnel | heartbeat under 30 s old | "Tunnel is not running. Run: uv run python -m family_watch.tunnel" |

Call now and auto-call are refused (503 with the red text) when Twilio or the tunnel is red.

**0.4 One command.** `uv run family-watch` starts the app without reload, starts the tunnel as a
child process, stops it on exit, and prints the local address when all four lights are green.

**0.5 Demo data.** Fix María to Español with 2.5 (edit), or remove and re-add. Remove Andy and Jogn.

Check: with the tunnel stopped, the page shows the red tunnel text within 30 s and Call now is
disabled with that reason. With it started, all four lights are green.

## 5. Phase 1: never wrong

**1.1 One status function.** New `src/family_watch/status.py` with a pure function
`person_status(person, alert, call, now, health) -> {state, label, at, needs_you, stale}`.
`/api/state` returns it per person as `status`. The page renders it and stops deriving its own
(`levelBadge`, `safeBadge`, `callState` go away). A call counts only when
`call.alert_id == alert.id`. This fixes C and gives every later item one place to live.

| state | When | Label | needs_you |
| --- | --- | --- | --- |
| `unchecked` | no alert | Not checked | no |
| `check_failed` | this person's last check errored | Check failed: reason | no |
| `clear` | level clear, every search succeeded | No alerts found · 11:42 AM | no |
| `incomplete` | level clear, a search failed | Check incomplete | no |
| `watch` | level watch | Watch | no |
| `act` | level act, no call for this alert | Act now · not called | yes when channel is none, or Twilio or tunnel is red |
| `calling` | call queued or ringing | Calling... | no |
| `on_call` | call in progress | On the call | no |
| `safe` | key 2 | Safe · pressed 2 at 11:42 AM | no |
| `needs_help` | key 3 | Needs help · pressed 3 at 11:42 AM | yes |
| `unconfirmed` | call completed, no 2 or 3 | Answered, did not confirm | yes after the last attempt |
| `no_answer` | no-answer, busy, failed, canceled | No answer, or Call failed: reason | yes after the last attempt |

`stale` is true when a live alert is over 60 minutes old. The page greys it and Call now asks for
a fresh check first. Replay alerts never go stale.

**1.2 Replay that survives the network** (E).
- Ship `src/family_watch/fixtures/airport-fire-2024.json`: the Tavily results for the demo cities
  (Rancho Santa Margarita, Irvine, Westminster), recorded once from a real run by a small
  `python -m family_watch.record` script.
- Replay order: live Tavily, else the fixture for that city. Then live Claude, else this
  person's cached alert.
- Key the cache by scenario, person id, name, city and language, so it can never greet someone else.
- Put the timeouts inside (Tavily 12 s, Claude 60 s) and catch them there. Today the outer 90 s
  timeout at `app.py:192` cancels the function before the fallback runs.
- Set `alert.origin` to `live`, `fixture` or `cached`. The page shows a "Saved copy" chip for the
  last two.

**1.3 A failed search is not an all-clear** (F). `search_near` also returns
`{queries: [{q, ok, count, ms}], partial}` and the alert stores it as `search`. A person whose check
raised gets `check_errors[person_id] = {message, at}` and keeps the old alert, marked stale.
`last_check_at` moves only when at least one person succeeded. Every card shows its own check time.

**1.4 Call rules on the server** (I, G). `POST /api/call/{id}` returns 409 for a Dashboard-only
person and for a call still open. A call that is still open 5 minutes after it was created is
closed as failed with "Lost track of this call", so nothing can block Call now forever.

**1.5 Bound the call** (H). Count plays on the call record. After the third play, say the fixed
`bye` line and hang up.

**1.6 Webhooks that cannot be guessed** (J). Make call ids `secrets.token_urlsafe(16)`. In every
`/twilio/*` handler, when the stored call has a `sid` and the form's `CallSid` differs, return 403.
Both work on a trial account, which sends no signature. Keep `FW_STRICT_SIGNATURE` as it is.

**1.7 Place cleanup** (B). In `PersonIn`: collapse spaces, strip trailing punctuation, drop a
trailing ", CA" or ", California". Add one helper `place(person)` that returns
`"<city>, California"` when there is no comma and the text as typed when there is
("Dover, NJ"). Use it in both `search.py` and `brain.py:95`, which each hard-code "California"
today. The form gets a `<datalist>` of the 34 Orange County cities.

**1.8 Phone and duplicates.** Accept 11 digits starting with 1. Return 409 when the same name and
phone already exist.

**1.9 Message guard gaps** (`brain.py:71-80`).
- "9-1-1", "9 1 1" and "９１１" are not recognised today, so the 911 line is added a second time.
  Normalise them to the spoken form first.
- `PHONE_LIKE` also deletes dates written like 2024-09-10. Require at least 7 digits in a match.

New selftest checks: status table rows (stale safe, unconfirmed, needs_help); replay with Tavily
mocked to fail uses the fixture; cached alert is not reused for a different name; partial search
gives `incomplete`; 409 for Dashboard-only and for an open call; third play ends with `bye`;
wrong `CallSid` gets 403; "Irvine, California." is stored as "Irvine"; "9-1-1" yields one 911 line.

## 6. Phase 2: close the loop and show the work

**2.1 Key 3 means "I need help".** It sets `call.help`, plays the fixed `help` line, and hangs up.
The last key pressed wins, so 3 after 2 is "needs help" and 2 after 3 is "safe".

Fixed strings to add to `config.LANGUAGES` (these were written by Claude; ask a native speaker to
confirm vi, ko and zh before real use). `menu` gains one sentence; `help` and `bye` are new.

| | Added to `menu` | `help` | `bye` |
| --- | --- | --- | --- |
| es | Presione 3 si necesita ayuda. | Le avisamos a su familia que usted necesita ayuda. Si está en peligro, cuelgue y llame al nueve uno uno. | Vamos a terminar esta llamada. Si necesita ayuda, llame al nueve uno uno. Adiós. |
| vi | Xin bấm số 3 nếu quý vị cần giúp đỡ. | Chúng tôi đã báo cho gia đình biết quý vị cần giúp đỡ. Nếu đang gặp nguy hiểm, xin gác máy và gọi chín một một. | Cuộc gọi này sẽ kết thúc. Nếu cần giúp đỡ, xin gọi chín một một. Tạm biệt. |
| ko | 도움이 필요하시면 3번을 누르세요. | 가족에게 도움이 필요하다고 알렸습니다. 위험한 상황이면 전화를 끊고 구일일에 전화하세요. | 이제 전화를 마치겠습니다. 도움이 필요하시면 구일일에 전화하세요. 안녕히 계세요. |
| zh | 如果需要帮助，请按3。 | 我们已经通知您的家人您需要帮助。如果有危险，请挂断电话并拨打九一一。 | 本次通话即将结束。如需帮助，请拨打九一一。再见。 |
| en | Press 3 if you need help. | We told your family you need help. If you are in danger, hang up and call nine one one. | This call will now end. If you need help, call nine one one. Goodbye. |

**2.2 A background loop owns calls** (D, G). Add a FastAPI lifespan task that ticks every 2 s and:
- polls Twilio for open calls (move `_refresh_call_statuses` out of `GET /api/state`; run the
  blocking fetch with `asyncio.to_thread`);
- applies the 5-minute expiry from 1.4;
- retries once: when an act-level call ends as `unconfirmed` or `no_answer`, set `retry_at` to
  now plus `FW_RETRY_S` (default 120) and place attempt 2 then. After attempt 2, `needs_you` is true;
- never places a call to a phone number that already has an open call (two relatives on one
  landline are called one after the other).

The selftest's `TestClient` does not start lifespan, so test the tick function by calling it directly.

**2.3 "Needs you" on the page.** A red bar at the top lists each person with `needs_you`, the
reason, a `tel:` link to phone them, and Call again. When it first appears, play a short sound and
raise a browser notification (ask permission on the first Check click).

**2.4 Live pipeline and trail.**
- `POST /api/check` returns 202 at once and runs in a background task (keep a reference to the
  task; reset `store.checking` in `finally`). The page already keys off `state.checking`.
- While it runs, `/api/state` carries `progress[person_id] = {step, text}`, for example
  "Tavily: searching near Irvine", then "Claude: reading 12 articles, writing the call in Spanish",
  then "Calling".
- The store keeps `events`, capped at 300, written by the server as finished sentences:
  "Tavily: 12 articles from 2 searches in 4.7 s", "Claude cited 3 of 12 in 12.2 s: Act now",
  "Calling ···0123", "Answered", "Pressed 2: safe". Mask phone numbers to the last four digits
  in events and in logs.
- The detail panel shows the selected person's events as "What happened", newest last.

**2.5 Edit a person and name the caller.**
- `PATCH /api/people/{id}`. Changing city or language drops that person's alert.
- `PUT /api/settings` with `organizer_name`. The prompt then opens the call with "Family Watch,
  calling for <organizer_name>". Older people hang up on unknown robocalls; hearing a relative's
  name in the first sentence is what keeps them on the line.

## 7. Phase 3: watches on its own, cheaply

**3.1 Monitor.** `settings.monitor = {enabled, interval_min}` (default off, 30). The loop from 2.2
runs a live check when due, and `/api/state` returns `next_check_at`. The page shows a switch and
"Next check in 12:41". The monitor only ever runs the live scenario.

**3.2 One call per incident.** Replace the 30-minute rule at `app.py:171`. Auto-call a person only
when the level is act, their channel is call, no call is open, and they have not answered an
auto-call in the last 6 hours. Failed and unanswered attempts do not count as answered. Replay
calls do not count against live ones. Call now is never limited. Without this, a monitor would
phone Grandma every half hour all night about the same fire.

**3.3 Spend less per check.**
- Search once per place per check. Two relatives in Irvine share one set of results.
- No results: write a "No alerts found" alert with `origin: "no-results"` and skip Claude.
- Same results as last time (hash of the sorted URLs) and the alert is under 6 hours old: keep the
  alert, update `checked_at`, skip Claude.
- The monitor uses `search_depth="basic"`; Check now keeps `advanced`. Tavily bills 1 credit for
  basic and 2 for advanced (confirm on their pricing page). At 30 minutes and two queries that is
  about 96 credits a day per city, so show the interval choice honestly.
- The page polls every 1 s while a check or call is open, every 4 s otherwise, and not at all
  while the tab is hidden.

**3.4 Stronger evidence before a call.** Add a third query limited with Tavily's
`include_domains` to official sources, and mark sources `official` when the host ends in `.gov` or
`.ca.us` or is one of `ocfa.org`, `ocgov.com`, `sce.com`, `sdge.com`. Keep `act` only when the
cited sources include one official source or two different domains; otherwise downgrade to watch.
Today one article, or one page with planted text, is enough to ring a phone. The Airport Fire
replay cited three separate outlets and still passes.

## 8. Phase 4 (stretch): ask a question during the call

Grandma presses 4, asks "¿Tengo que salir de mi casa?", and hears an answer in Spanish drawn from
the sources. The dashboard shows her question and the answer with an English translation.

Constraints that shape the design:
- **Twilio drops a webhook that takes longer than about 15 s**, and Tavily plus Claude can take
  longer. So `/twilio/ask` stores the question, starts the work in the background, and answers at
  once with the fixed `wait` line, a 4 s pause and a redirect to `/twilio/answer?n=1`. That
  handler speaks the answer when ready, or pauses and redirects again, up to 5 times, then says
  the fixed `unknown` line and returns to the menu.
- **Speech recognition is solid for es-US and en-US only.** Twilio's docs list vi-VN and ko-KR
  under experimental models and do not confirm Mandarin. Add `ask: True` to `es` and `en` in
  `config.LANGUAGES` and offer key 4 only there.
- **The room will be loud.** Add an "Ask as María" text box to the detail panel that runs the same
  pipeline through `POST /api/ask/{person_id}` and plays the answer with Preview voice. Demo the
  phone path if it works in rehearsal, and the text box if it does not.

Build:
- TwiML: `<Gather input="speech" language="es-US" speechTimeout="auto" timeout="6"
  actionOnEmptyResult="true" action="/twilio/ask?...">` with the fixed `ask` line inside. Twilio
  posts `SpeechResult`.
- Keep the search results Claude saw on the alert as `evidence` (not sent to the page). The answer
  uses that plus one fresh Tavily search on the alert's English headline and place.
- Claude call: same shape as `brain.assess` (`claude-opus-5-5`, structured output with
  `answer_native`, `answer_en`, `asked_en`, `source_indexes`), `effort: "low"`. If it is still
  slow, `speed="fast"` on Opus 5.5 is the next lever at twice the price; a smaller model is
  Miguel's call. Same rules as the alert: only what sources say, 50 words at most, no order to
  stay or leave unless a source states one for their area, and the result goes through
  `_safe_message`.

| | Added to `menu` | `ask` | `wait` | `unknown` |
| --- | --- | --- | --- | --- |
| es | Presione 4 para hacer una pregunta. | Diga su pregunta ahora. | Un momento, estoy buscando la respuesta. | No tengo esa información en este momento. |
| en | Press 4 to ask a question. | Ask your question now. | One moment, I am looking for the answer. | I do not have that information right now. |

## 9. Contract changes

All additions; existing fields keep their meaning. The orchestrator records this as a new decision
in `workflow/DECISIONS.md` and updates `architecture/architecture.md`.

```jsonc
// GET /api/state, new keys
"status":   {"p_ab12": {"state": "safe", "label": "Safe · pressed 2 at 11:42 AM", "at": "...Z",
                        "needs_you": false, "stale": false}},
"progress": {"p_ab12": {"step": "searching", "text": "Tavily: searching near Irvine"}},   // only while checking
"events":   [{"at": "...Z", "person_id": "p_ab12", "kind": "key", "text": "Pressed 2: safe"}],  // last 100, newest last
"health":   {"claude": {"ok": true, "detail": ""}, "tavily": {...}, "twilio": {...}, "tunnel": {...}},
"settings": {"organizer_name": "Miguel", "monitor": {"enabled": false, "interval_min": 30}},
"next_check_at": null,
"check_errors": {"p_cd34": {"message": "Tavily search failed", "at": "...Z"}}

// Alert, new fields
"checked_at": "...Z",                       // last check that confirmed it; created_at = when written
"origin": "live",                           // live | fixture | cached | no-results
"search": {"queries": [{"q": "...", "ok": true, "count": 6, "ms": 2100}], "results": 12, "partial": false},
"timing": {"search_ms": 4700, "claude_ms": 12200},
"sources": [{"title": "...", "url": "...", "published_date": "...", "official": true}]

// Call, new fields
"help": false, "attempt": 1, "plays": 1, "retry_at": null,
"questions": [{"at": "...Z", "asked": "...", "asked_en": "...", "answer_native": "...", "answer_en": "..."}]  // Phase 4
```

| Method | Path | Change |
| --- | --- | --- |
| POST | /api/check | Returns 202 `{started: true}` at once; 409 while one runs |
| POST | /api/call/{id} | New 409s (Dashboard-only, call open) and 503 with the health text |
| PATCH | /api/people/{id} | New. Same body as POST, all fields optional |
| PUT | /api/settings | New. `{organizer_name?, monitor?}` |
| POST | /api/ask/{id} | Phase 4. `{question}` returns the answer object |
| POST | /twilio/gather | Key 3 is help; third play ends the call; wrong `CallSid` is 403 |
| POST | /twilio/ask, /twilio/answer | Phase 4 |

## 10. Work lists by lane

**Backend** (`src/family_watch/`): 0.2, 0.3, 0.4, all of Phase 1 except the datalist, 2.1, 2.2,
the server half of 2.4 and 2.5, Phase 3, Phase 4 server.

**Frontend** (`web/`), against section 9:
- Health lights in the status strip; red lights show `detail`.
- "Needs you" bar with `tel:` link, sound and notification (2.3).
- Card badge and time from `status`; per-card `progress.text` while checking.
- Detail panel: "What happened" from `events`; a "Why" line from `alert.search` and `timing`;
  sources with date and an Official chip; "Saved copy" chip from `origin`; greyed when `stale`.
- Edit person; organizer name; monitor switch with countdown.
- City datalist; poll timing from 3.3.
- Update `?mock=1` to the new contract so the page can be built and shown without the backend.
- Keep the rule from the first build: `textContent` only, never `innerHTML`.

Invariants from `CLAUDE.md` still hold: secrets only in `.env`; the call repeats only what sources
say and ends with 911; never call a number the human did not enter; no commits without the human.

## 11. Edge cases

"Item" is where this plan handles it. "Holds" means today's behavior is already right; keep it.

| Case | Today | Target | Item |
| --- | --- | --- | --- |
| **Setup** | | | |
| City typed as "Irvine, California." or "Dover,NJ." | Searched and prompted with "California" appended | Cleaned; other states kept as typed | 1.7 |
| Same city name in another state | Prompt rule excludes it | Holds | |
| Phone typed as 1714... (11 digits) | Rejected | Accepted | 1.8 |
| Same person added twice | Two calls | 409 | 1.8 |
| Two relatives share one phone | Second call hits busy | Called one after the other | 2.2 |
| Number not verified on a Twilio trial | Fails at call time with a hint | Same, plus `no_answer` state and "needs you" | 1.1 |
| Wrong language picked | Remove and re-add | Edit | 2.5 |
| Person removed during a check or call | Alert dropped; webhook hangs up | Holds | |
| **Search** | | | |
| One of two searches fails | Can read "All clear" | "Check incomplete" | 1.3 |
| All searches fail, key missing, quota used up | Banner; old alert looks current; "Last check" moves | Per-person error, old alert stale, red Tavily light | 1.3, 0.3 |
| No results | Claude is called; "All clear" | "No alerts found"; Claude skipped | 3.3 |
| Old story resurfaces | Prompt ignores news older than 3 days | Holds; source dates shown | 2.4 |
| Page with planted instructions | Output limited by schema; fixed menu; numbers stripped; act needs a source | Act also needs an official source or two domains | 3.4 |
| **Assessment** | | | |
| Claude times out, rate limits, refuses, or is cut off | Error; replay fallback skipped on timeout | Fallback runs; error shown per person | 1.2, 1.3 |
| Message writes 911 as "9-1-1" | 911 line said twice | Said once | 1.9 |
| Message contains a date like 2024-09-10 | Date deleted as a phone number | Kept | 1.9 |
| Replay fallback for a different relative | Greets the first relative by name | Cache is per person | 1.2 |
| Level flips act, watch, act across checks | Re-called after 30 min | One answered auto-call per 6 h | 3.2 |
| New alert after pressing 2 | Still SAFE | Status follows the new alert | 1.1 |
| Call now on an alert from hours ago | Reads old news | Stale; asks for a fresh check | 1.1 |
| **Call** | | | |
| Tunnel dead or address stale | Call connects to an error message; "Call ended" | Refused up front with the reason | 0.2, 0.3 |
| No answer or busy | Red text | Retry once after 2 min, then "needs you" | 2.2 |
| Voicemail answers | "Call ended" | "Did not confirm", retry, then "needs you" | 1.1, 2.2 |
| Answers and hangs up early | "Call ended" | Same as voicemail | 1.1, 2.2 |
| Presses 1 or a wrong key again and again | Loops without limit | Three plays, then goodbye | 1.5 |
| Presses nothing | Plays twice, hangs up, "Call ended" | "Did not confirm" | 1.1 |
| Presses 2 by mistake but needs help | No way to say so | Key 3; last key wins | 2.1 |
| Status never arrives from Twilio | "Calling..." forever; Call now blocked | Closed after 5 min | 1.4 |
| Dashboard closed during a call | Status frozen until reopened | Background loop keeps it current | 2.2 |
| Direct API call for a Dashboard-only person | Call placed | 409 | 1.4 |
| Forged webhook marks someone safe | Possible with a guessed 32-bit id | Long ids and `CallSid` match | 1.6 |
| Twilio delivers a webhook twice | Key recorded twice; no harm | Holds | |
| Trial preamble swallows the first key | Person must press again | In the demo script | 12 |
| **Running it** | | | |
| Tunnel process killed | Stale address trusted | Heartbeat expires it in 30 s | 0.2 |
| Venue DNS cannot resolve the new tunnel name | Looks down from the laptop, works for Twilio | Health uses the heartbeat, not a fetch | 0.2 |
| Server restarts during a check | `checking` resets; no alert written | Holds; progress clears | |
| Two tabs press Check now together | Second gets 409 | Holds | |
| `state.json` grows (`call_alerts` and the cache are never pruned) | 37 KB after one hour | Prune `call_alerts` to live calls; cap events at 300 | 2.4 |

## 12. Phase 5: rehearse, record, submit

**Rehearsal** (this also warms the per-person replay cache from 1.2):
1. `uv run family-watch`; four green lights.
2. Family: María (Grandma, Rancho Santa Margarita, Español, Miguel's verified phone, Call);
   Tuấn (Dad, Westminster, Tiếng Việt, Dashboard only); Jin (Aunt, Irvine, 한국어, Dashboard only).
3. Run the demo below twice, start to finish. Record the second run on screen with phone audio.
4. Check the page at phone width (390 px). The layout has never been checked in a real browser.

**Demo, about 3 minutes:**
1. **Why** (20 s). "About 600,000 people in Orange County speak English less than very well. In the
   January 2025 Los Angeles fires, county alerts went out in English and Spanish only, and a UCLA
   brief counted about 12,000 Asian Americans with limited English inside the evacuation zones. My
   grandmother does not read those alerts or use apps. She answers her phone."
2. **It is live** (25 s). Press Check now. The cards show Tavily searching and Claude reading.
   Today's result: "No alerts found", with the time.
3. **The call** (70 s). Press Replay: Airport Fire. María turns Act now and the phone rings on
   speaker. Press any key for Twilio's trial message, wait for the Spanish voice ("Esta es una
   prueba..."), then press 2. The card turns Safe with the time. Open "What happened".
4. **When it goes wrong** (25 s). Call again and decline. Show "No answer", the retry countdown,
   then the red "needs you" bar. Mention key 3.
5. **Why you can trust it** (25 s). Sources with dates. It repeats only what sources say. Code
   removes every phone number except 911. The menu is fixed text, not written by the model. A
   replay always says it is a test.
6. **Next** (15 s). Text messages, county and Weather Service alert feeds, more languages.

Fallbacks, in order: the "Saved copy" replay; the "Ask as María" box if Phase 4 speech fails; the
recording; `?mock=1`, which is labeled as simulated.

The Orange County figure comes from older sources (lep.gov map: 602,409; OCTA 2012: 604,854,
21.4% of residents aged 5 and up). Check Census ACS table B16004 for the county before quoting a
year. Sources: https://lep.gov/node/746,
https://www.octa.net/uploadedFiles/MainSite/Content/Company/2012%20LEP%20Revised.pdf,
https://newsroom.ucla.edu/releases/increased-access-asian-american-language-assistance-needed-emergencies

**Submission:** a README with the one-line pitch, a screenshot of the dashboard mid-call, the four
commands, the safety rules, and a "what is simulated" note (replay is a historical drill; the trial
account calls verified numbers only).

## 13. Not doing, and why

- **Accounts, hosting, multiple families.** Out of scope in the architecture; nothing in the demo needs them.
- **Text messages.** US numbers need carrier registration that cannot finish today.
- **Weather Service and Cal Fire feeds.** The right next step, because it would make "act" depend
  less on news search. Too much new surface for the time left.
- **Vietnamese, Korean and Mandarin speech questions.** Twilio support is experimental or unconfirmed.
- **Calling the organizer when someone needs help.** On a trial account the only callable number
  is the one playing Grandma. The page bar, sound and notification cover the demo.
- **Slower speech for older listeners** (SSML rate). Worth doing, but the first session saw a
  voice change produce a silent call, so it needs its own test call per language.
- **Prompt caching and a cheaper model.** The system prompt is too short to cache. The model stays
  `claude-opus-5-5` unless Miguel chooses otherwise.
