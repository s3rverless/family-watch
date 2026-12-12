You are a coding worker (task T004) in the Family Watch repo. Read CLAUDE.md and the
"Data shapes" and "HTTP API" sections of architecture/architecture.md first. You own ONLY the
web/ directory. Do not edit any other path. Do not commit. No network calls, no package installs.

Build the single-page frontend as three files: web/index.html, web/app.js, web/styles.css.
Plain HTML/CSS/vanilla JS (ES modules ok), no frameworks, no CDN, no build step. FastAPI serves
web/ at "/" and the API at /api/*, same origin.

Who uses it: the bilingual family member (organizer) at a hackathon demo on a laptop projector, and
judges watching. It must look calm, trustworthy and polished: warm off-white background, deep ink
text, generous spacing, large readable type (system font stack), rounded cards, subtle borders,
no gradients or emoji. Status colors: Act now = red, Watch = amber, All clear = green, Not checked = gray,
Safe = green badge. Responsive: two columns (family list | detail) on wide screens, stacked on mobile.

Header: "Family Watch" + one line "Calls your family in their language when danger is near."
Controls: [Check now] (POST /api/check {scenario:"live", auto_call}), [Replay: Airport Fire, Sept 2024]
(scenario "airport-fire-2024"), a checkbox "Auto-call when Act now" (default on), [Reset] (POST /api/reset).
While a check runs (button state or state.checking) show "Checking news near each person..." and disable
the check buttons; checks can take ~20 s. Status strip: last check time; Twilio ready or the reason calls are
off (config.twilio_ready false -> "Calls off: add Twilio keys to .env"; public_url null -> "Keypress replies
off: no public URL"); state.last_error in a dismissible red banner.

Family list: one card per person: name + relation, city, language label (config.languages[code].label),
status pill from alerts[person.id].level, the alert headline_en, and call state from calls[person.id]:
queued/ringing -> "Calling...", in-progress -> "On the call", completed -> "Call ended", busy/no-answer/
failed/canceled -> that state with error text; safe === true -> a prominent green "SAFE - pressed 2" badge.
When a person becomes safe (false -> true between polls), flash the card green for ~2 s.
Clicking a card selects it. Empty state: "Add your first family member" with the form visible.

Detail panel for the selected person: headline_en, summary_en, then two side-by-side boxes:
"What they hear (<language label>)" = message_native and "English translation" = message_en.
Sources: list of links (target=_blank rel=noopener noreferrer). Buttons: [Preview voice] uses
window.speechSynthesis with lang = config.languages[code].speech_lang, choosing a matching installed
voice when available, toggles to [Stop]; [Call now] -> POST /api/call/{id}, disabled with a visible reason
when twilio_ready is false, there is no alert yet, or channel is "none"; [Remove] -> DELETE /api/people/{id}
after an inline "Are you sure?" second click (never use alert/confirm/prompt dialogs).
Before any check: "Not checked yet. Press Check now or Replay."

Add person form (collapsible "+ Add family member"): name, relation, phone (placeholder +17145550123,
hint "Twilio trial calls only verified numbers"), city, language select built from config.languages,
channel select (Call / Dashboard only = "none"). POST /api/people; show the server's 422/400 `detail`
inline (detail may be a string or FastAPI's list of {msg}); clear the form on success.

Data flow: poll GET /api/state every 2000 ms and on every action; re-render list, detail and status
without touching the add-form inputs (don't wipe what the user is typing). Keep selection across polls.
Security: render all server data with textContent / createElement, never innerHTML with data.
Only allow http(s) source URLs as links.

Mock mode for development: if the URL has ?mock=1, replace fetch calls with an in-file mock API
holding 3 people (Maria, Grandma, Rancho Santa Margarita, es, act, fire headline, Spanish message +
English; Tuan, Dad, Westminster, vi, watch, smoke; Jin, Aunt, Irvine, ko, clear) with plausible fields
per the contract, config.twilio_ready true, public_url set, languages
{es:{label:"Español",speech_lang:"es-US"}, vi:{label:"Tiếng Việt",speech_lang:"vi-VN"},
ko:{label:"한국어",speech_lang:"ko-KR"}, zh:{label:"中文 (普通话)",speech_lang:"zh-CN"},
en:{label:"English",speech_lang:"en-US"}}. In mock, Call now goes queued -> ringing -> in-progress ->
completed with digits ["2"] and safe true over ~6 s, and checks take ~2 s.

Finish with a short report: files written, what works, what you could not verify (you cannot open a
browser), and anything in the contract that was ambiguous.
