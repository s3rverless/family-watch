# Family Watch architecture

Status: approved 2026-12-12 (hackathon build, 4 hours). Owner: the human; orchestrator: Claude Code.

## Purpose

Family Watch phones family members who don't speak English or use tech, in their own
language, when a wildfire, smoke, power outage, road closure or heat wave hits near them.
A bilingual family member (the organizer) sets it up in a web page. The protected person
only answers a phone call and presses a key.

Event: Claude Community x Tavily Build Day, Orange County, track "Ready for Anything".

## Required outcomes

- R001 Organizer can add, list and remove family members (name, relation, phone, city, language, channel).
- R002 A check searches recent news near each person's city with Tavily and stores the sources.
- R003 Claude turns those results into a level (clear / watch / act), an English summary, and a
       short spoken message in the person's language plus its English translation, citing sources.
       The message only repeats what the sources say, never invents distances or routes, and ends with 911.
- R004 An "act" level places a Twilio voice call automatically (organizer can also press Call now).
       The call speaks the message in the person's language, then: press 1 = repeat, press 2 = "I'm safe".
- R005 Keypress 2 marks the person Safe; the dashboard shows call progress (ringing, answered, digits).
- R006 Replay mode runs the pipeline against a past event (Airport Fire, Orange County, Sept 2024) so
       the demo works when nothing is happening live. A saved fixture covers network failure.
- R007 Dashboard: one row per person with status, language, call state; a detail view with the native
       message, English translation, sources, Preview voice (browser speech), Call now.
- R008 Languages: Spanish (es), Vietnamese (vi), Korean (ko), Mandarin Chinese (zh), English (en).

Optional: SMS channel, automatic check every 15 minutes, call-back Q&A in the person's language.

## Stack

Python 3.12+ managed with uv; FastAPI + uvicorn; anthropic SDK (`claude-opus-5-5`, structured JSON
output); tavily-python; twilio; one static page (vanilla HTML/CSS/JS, no build step) served by FastAPI;
state in `data/state.json`; cloudflared quick tunnel for Twilio callbacks. Secrets in `.env` only.

## Layout and ownership

```
src/family_watch/      backend (orchestrator owns)
  app.py               FastAPI routes, static mount, Twilio webhooks
  config.py            env loading, language table (labels, Twilio voices, browser speech codes)
  store.py             JSON state, thread-safe
  search.py            Tavily queries per person
  brain.py             Claude assessment -> Alert
  phone.py             Twilio call + TwiML
  scenarios.py         replay scenarios and saved fixtures
web/                   frontend (Codex owns): index.html, app.js, styles.css
data/                  runtime state (gitignored)
```

## Data shapes (shared contract)

```jsonc
// Person
{"id": "p_ab12", "name": "María", "relation": "Grandma", "phone": "+17145550123",
 "city": "Rancho Santa Margarita", "language": "es", "channel": "call"}   // channel: call | none

// Alert (latest per person)
{"id": "a_cd34", "person_id": "p_ab12", "created_at": "2026-12-12T18:20:00Z",
 "scenario": "live",                         // live | airport-fire-2024
 "level": "act",                             // clear | watch | act
 "hazard": "fire",                           // fire | smoke | outage | road | heat | storm | none
 "headline_en": "Airport Fire evacuation order near Rancho Santa Margarita",
 "summary_en": "Two to three plain sentences for the organizer.",
 "message_native": "Spoken message in the person's language (about 30 seconds).",
 "message_en": "English translation of message_native.",
 "sources": [{"title": "OC Fire Authority update", "url": "https://..."}]}

// Call (latest per person)
{"id": "c_ef56", "person_id": "p_ab12", "alert_id": "a_cd34", "sid": "CA...",
 "status": "queued",       // queued | ringing | in-progress | completed | busy | no-answer | failed | canceled
 "digits": ["1", "2"], "safe": true, "created_at": "...", "updated_at": "...", "error": null}
```

## HTTP API (shared contract)

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| GET | /api/state | | `{people: Person[], alerts: {person_id: Alert}, calls: {person_id: Call}, config: {twilio_ready: bool, public_url: str or null, languages: {code: {label, speech_lang}}}, checking: bool, last_check_at: str or null, last_error: str or null}` |
| POST | /api/people | `{name, relation, phone, city, language, channel}` | Person (201); 422 on invalid input |
| DELETE | /api/people/{id} | | `{ok: true}` |
| POST | /api/check | `{scenario: "live" or "airport-fire-2024", auto_call: bool}` | `{alerts: Alert[]}` (runs all people in parallel; may take ~20 s) |
| POST | /api/call/{person_id} | | Call; 409 if no alert yet; 503 if Twilio not configured |
| POST | /api/reset | | `{ok: true}` clears alerts and calls, keeps people |
| POST | /twilio/gather?call_id= | Twilio form | TwiML |
| POST | /twilio/status?call_id= | Twilio form | 204 |

The page polls `GET /api/state` every 2 seconds. Errors return `{detail: "..."}`.

## Call flow

1. `calls.create(to, from_, twiml=...)` with inline TwiML: `<Gather numDigits=1 action=PUBLIC_URL/twilio/gather>`
   wrapping `<Say language voice>` of the message, then the menu line in the same language.
2. Digit 1 -> say again. Digit 2 -> mark safe, say thank-you in their language, hang up.
3. Without PUBLIC_URL the call still speaks the message twice; keypress and status updates are off.

## Failure behavior

- Tavily or Claude error for one person -> that person's alert is not replaced; `last_error` is set.
- Replay with network failure -> saved fixture in `scenarios.py`.
- Twilio not configured -> Call buttons disabled with a reason; check still works.
- Webhooks validate the Twilio signature when TWILIO_AUTH_TOKEN and PUBLIC_URL are set.

## Exclusions

No accounts or login, no multi-tenant storage, no production hosting, no medical or legal advice.

## Later additions

The MVP upgrade (D004, D005) extended the data shapes and the HTTP API. The current contract is in
`MVP-UPGRADE.md` sections 0 and 9.
