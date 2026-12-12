# Changes to the approved architecture

Baseline: architecture/architecture.md (2026-12-12).

- D001 2026-12-12 (T003): Public URL may come from `data/public_url.txt`, written by
  `uv run python -m family_watch.tunnel` (cloudflared quick tunnel); PUBLIC_URL in .env still wins.
  Why: avoid editing .env while the human is filling in secrets. Reversible implementation detail.
- D002 2026-12-12 (T003/T004): Without a public URL, GET /api/state polls Twilio (at most every 3 s
  per open call) for call status. Why: the page disables Call now while a call is open; without
  callbacks a call would stay "queued" forever. Found while integrating Codex's page.
- D003 2026-12-12 (T003): Twilio trial account constraints. Calls are created with a raw POST of
  only To, From, Url (Url = /twilio/voice on the tunnel); the SDK's extra parameters, inline Twiml,
  Method and status-callback options are rejected on trial. Call status comes from polling (3 s).
  From number normalized to E.164. Trial calls arrive through a Twilio proxy without
  X-Twilio-Signature, so signature failures are logged, and blocked only with FW_STRICT_SIGNATURE=1
  (human accepted the exposure for the demo). Voices switched from Google Chirp3-HD to Polly neural
  (es, ko, zh, en) and Google Wavenet (vi); Chirp3 produced a silent call on trial.
- D004 2026-12-12 (T009/T010): Contract additions per MVP-UPGRADE.md section 9 as built (section 0 lists the
  differences): server-computed `status`, `progress`, `events`, `questions`, `health`, `settings`,
  `check_errors`; POST /api/check returns 202 and runs in the background; new PATCH /api/people/{id},
  PUT /api/settings, POST /api/ask/{id}, /twilio/ask, /twilio/answer, /twilio/ping.
- D005 2026-12-12 (T009): Call rules moved to the server and a background engine: one retry for an urgent
  unconfirmed call, then "needs you"; key 3 = needs help; at most three plays per call; unguessable call ids
  plus a CallSid match on webhooks (works on trial accounts, which send no signature).
