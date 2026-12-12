const $ = (id) => document.getElementById(id);
const OPEN_CALL = ["queued", "ringing", "in-progress", "waiting"];
const TONES = { safe: "green", clear: "green", watch: "amber", incomplete: "amber", unconfirmed: "amber", check_failed: "amber", act: "red", needs_help: "red", no_answer: "red", calling: "blue", on_call: "blue", unchecked: "grey" };
const HEALTH = [["claude", "Claude"], ["tavily", "Tavily"], ["twilio", "Twilio"], ["tunnel", "Tunnel"]];
const PERSON_FIELDS = ["name", "relation", "phone", "city", "language", "channel"];
const params = new URLSearchParams(location.search);
const mockMode = params.get("mock") === "1";
const request = mockMode ? createMockAPI(params.get("demo") || "") : fetch.bind(window);
const speechAvailable = "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
const pending = new Set();
const flashes = new Map();
const signatures = new Map();
const askDrafts = new Map();
const askErrors = new Map();
const askWaiting = new Map();
let state = null;
let selectedId = null;
let editingId = null;
let removeConfirmation = null;
let actionError = "";
let connectionError = "";
let dismissedServerError = null;
let languageSignature = "";
let refreshPromise = null;
let refreshAgain = false;
let speakingKey = null;
let utterance = null;
let needsKnown = null;
let audioContext = null;
let permissionAsked = false;
let nameDirty = false;
let settingsBusy = 0;
let settingsChain = Promise.resolve();
let settingsNoteTimer = null;
let pollTimer = null;
let composing = false;

/* ---------- small helpers ---------- */

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function button(text, className, key, handler) {
  const node = el("button", className, text);
  node.type = "button";
  node.dataset.focus = key;
  node.addEventListener("click", handler);
  return node;
}

function setText(node, text) { if (node.textContent !== text) node.textContent = text; }

function parseTime(value) {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

function clock(value, withSeconds = false) {
  const date = parseTime(value);
  if (!date) return "";
  return date.toLocaleTimeString([], withSeconds ? { hour: "numeric", minute: "2-digit", second: "2-digit" } : { hour: "numeric", minute: "2-digit" });
}

function dayText(value) {
  if (!value) return "";
  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value).trim());
  const date = dateOnly ? new Date(Number(dateOnly[1]), Number(dateOnly[2]) - 1, Number(dateOnly[3])) : new Date(value);
  if (Number.isNaN(date.getTime())) return String(value).slice(0, 40);
  return date.toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
}

function mmss(ms) {
  const total = Math.max(0, Math.ceil(ms / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

function seconds(ms) { return `${(ms / 1000).toFixed(1)} s`; }
function count(number, one, many) { return `${number} ${number === 1 ? one : many || `${one}s`}`; }

function countdown(until, prefix, done, className) {
  const node = el("span", className || "countdown");
  node.dataset.until = until;
  node.dataset.prefix = prefix;
  node.dataset.done = done;
  paintCountdown(node);
  return node;
}

function paintCountdown(node) {
  const target = parseTime(node.dataset.until);
  if (!target) return;
  const left = target.getTime() - Date.now();
  setText(node, left > 0 ? `${node.dataset.prefix}${mmss(left)}` : node.dataset.done);
}

function paint(id, signature, build) {
  if (signatures.get(id) === signature) return;
  signatures.set(id, signature);
  $(id).replaceChildren(...build());
}

function progressLine(text, tag) {
  const line = el(tag, "progress-line");
  line.append(el("span", "spinner"), el("span", "", text));
  return line;
}

function sourceLink(source) {
  let url;
  try { url = new URL(source.url); } catch { /* Render invalid sources as plain text. */ }
  if (url && ["http:", "https:"].includes(url.protocol)) {
    const link = el("a", "", source.title || url.hostname);
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  }
  return el("span", "", source.title || "Source link unavailable");
}

/* ---------- server ---------- */

function errorText(detail) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => item.msg || "Invalid value").join("\n");
  return "Something went wrong. Please try again.";
}

async function api(path, method = "GET", body) {
  const options = { method, headers: { Accept: "application/json" } };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  if (method === "GET") options.cache = "no-store";
  const response = await request(path, options);
  let data = null;
  try { data = await response.json(); }
  catch { if (!response.ok || method === "GET") throw new Error("The server returned an unreadable response. Please try again."); }
  if (!response.ok) throw new Error(errorText(data?.detail));
  return data;
}

function normalize(next) {
  for (const key of ["alerts", "calls", "status", "progress", "questions", "health", "check_errors"]) next[key] ||= {};
  next.people ||= [];
  next.events ||= [];
  next.settings ||= {};
  next.settings.organizer_name ||= "";
  next.settings.monitor = { enabled: false, interval_min: 30, ...(next.settings.monitor || {}) };
  next.config ||= {};
  next.config.languages ||= {};
  return next;
}

function refresh() {
  if (refreshPromise) { refreshAgain = true; return refreshPromise; }
  refreshPromise = (async () => {
    do {
      refreshAgain = false;
      try {
        const next = normalize(await api("/api/state"));
        if (state) {
          for (const person of next.people) {
            const before = state.status[person.id]?.state;
            if (before && before !== "safe" && next.status[person.id]?.state === "safe") {
              flashes.set(person.id, Date.now() + 2000);
              setTimeout(() => { flashes.delete(person.id); render(); }, 2050);
            }
          }
        }
        noticeNeeds(next);
        state = next;
        connectionError = "";
        if (wantSelect && !selectApplied) {
          const wanted = next.people.find((person) => person.name === wantSelect || person.id === wantSelect);
          if (wanted) { selectedId = wanted.id; selectApplied = true; }
        }
        if (!state.last_error) dismissedServerError = null;
        if (!state.people.some((person) => person.id === selectedId)) {
          selectedId = state.people[0]?.id ?? null;
          removeConfirmation = null;
          stopVoice(false);
        }
        if (editingId && !state.people.some((person) => person.id === editingId)) {
          editingId = null;
          $("person-form").reset();
        }
        updateLanguages();
        if (state.people.length === 0) $("add-person").open = true;
      } catch (error) {
        connectionError = `Could not refresh Family Watch. ${error.message}`;
      }
      render();
    } while (refreshAgain);
  })().finally(() => { refreshPromise = null; schedulePoll(); });
  return refreshPromise;
}

function pollDelay() {
  if (!state) return 2000;
  const busy = state.checking || pending.has("check")
    || Object.values(state.calls).some((call) => OPEN_CALL.includes(call?.status))
    || Object.values(state.status).some((status) => status?.retry_at);
  return busy ? 1000 : 4000;
}

function schedulePoll() {
  clearTimeout(pollTimer);
  if (document.hidden) return;
  pollTimer = setTimeout(refresh, pollDelay());
}

function updateLanguages() {
  const languages = state.config.languages;
  const signature = JSON.stringify(languages);
  if (signature === languageSignature) return;
  languageSignature = signature;
  const select = $("language");
  const previous = select.value;
  select.replaceChildren(...Object.entries(languages).map(([code, language]) => {
    const option = el("option", "", language.label);
    option.value = code;
    return option;
  }));
  if (languages[previous]) select.value = previous;
}

function languageFor(person) {
  return state.config.languages[person.language] || { label: person.language, speech_lang: person.language };
}

function statusOf(id) {
  return state.status[id] || { state: "unchecked", label: "Not checked", at: null, needs_you: false, stale: false, retry_at: null, reason: "" };
}

/* ---------- needs you: sound and notification ---------- */

function primeAudio() {
  try {
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) return;
    audioContext ||= new Context();
    if (audioContext.state === "suspended") audioContext.resume().catch(() => {});
  } catch { /* Sound is optional. */ }
}

function beep() {
  try {
    // Only play on a running context, so a blocked sound never fires late on a later click.
    if (!audioContext || audioContext.state !== "running") return;
    const start = audioContext.currentTime + 0.02;
    for (const [offset, frequency] of [[0, 880], [0.24, 660], [0.48, 880]]) {
      const oscillator = audioContext.createOscillator();
      const gain = audioContext.createGain();
      oscillator.type = "sine";
      oscillator.frequency.value = frequency;
      gain.gain.setValueAtTime(0.0001, start + offset);
      gain.gain.exponentialRampToValueAtTime(0.22, start + offset + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + offset + 0.2);
      oscillator.connect(gain);
      gain.connect(audioContext.destination);
      oscillator.start(start + offset);
      oscillator.stop(start + offset + 0.22);
    }
  } catch { /* Sound is optional. */ }
}

function askNotificationPermission() {
  if (permissionAsked) return;
  permissionAsked = true;
  try {
    if ("Notification" in window && Notification.permission === "default") {
      const result = Notification.requestPermission();
      if (result?.catch) result.catch(() => {});
    }
  } catch { /* Notifications are optional. */ }
}

function noticeNeeds(next) {
  const now = new Set(next.people.filter((person) => next.status[person.id]?.needs_you).map((person) => person.id));
  if (needsKnown) {
    const fresh = next.people.filter((person) => now.has(person.id) && !needsKnown.has(person.id));
    if (fresh.length) beep();
    for (const person of fresh) {
      try {
        if ("Notification" in window && Notification.permission === "granted") {
          new Notification(`Family Watch: ${person.name} needs you`, { body: next.status[person.id].reason || next.status[person.id].label || "", tag: `family-watch-${person.id}` });
        }
      } catch { /* Notifications are optional. */ }
    }
  }
  needsKnown = now;
}

/* Screenshot helpers (used by video/capture.py): ?select=<name> picks a person on load, and
   ?focus=<heading text> shifts the page so that heading of the detail panel sits near the top. */
const wantSelect = params.get("select");
const wantFocus = params.get("focus");
let selectApplied = false;
function applyShotFocus() {
  if (!wantFocus) return;
  document.body.style.transform = "";
  const heading = [...document.querySelectorAll("#detail h2, #detail h3")].find((node) => node.textContent.startsWith(wantFocus));
  if (!heading) return;
  const top = heading.getBoundingClientRect().top + window.scrollY;
  document.body.style.transform = `translateY(${-Math.max(0, top - 48)}px)`;
}

/* ---------- rendering ---------- */

function render() {
  const active = document.activeElement;
  const focusKey = active?.dataset?.focus;
  const caret = focusKey && active.tagName === "INPUT" ? [active.selectionStart, active.selectionEnd] : null;
  renderControls();
  renderErrors();
  if (!state) return;
  renderStatusStrip();
  renderNeeds();
  renderList();
  renderDetail();
  applyShotFocus();
  if (focusKey && !active.isConnected) {
    const replacement = [...document.querySelectorAll("[data-focus]")].find((node) => node.dataset.focus === focusKey);
    if (replacement && !replacement.disabled) {
      replacement.focus({ preventScroll: true });
      if (caret && replacement.tagName === "INPUT") { try { replacement.setSelectionRange(caret[0], caret[1]); } catch { /* Not a text input. */ } }
    }
  }
}

function renderControls() {
  const checking = pending.has("check") || Boolean(state?.checking);
  const busy = !state || checking || pending.has("reset");
  $("checking").hidden = !checking;
  for (const id of ["check-live", "check-replay"]) $(id).disabled = busy || state.people.length === 0;
  $("reset").disabled = busy;
  setText($("reset"), pending.has("reset") ? "Resetting..." : "Reset");
  const editing = state?.people.find((person) => person.id === editingId);
  const saving = pending.has("add");
  $("add-submit").disabled = !state || saving || !$("language").value;
  setText($("add-submit"), editing ? (saving ? "Saving..." : "Save changes") : (saving ? "Adding..." : "Add family member"));
  setText($("form-summary"), editing ? `Edit ${editing.name}` : "+ Add family member");
  $("cancel-edit").hidden = !editing;
  $("add-person").classList.toggle("editing", Boolean(editing));
  if (!state) return;

  const nameInput = $("organizer-name");
  const toggle = $("monitor-enabled");
  const interval = $("monitor-interval");
  const { organizer_name: organizer, monitor } = state.settings;
  for (const node of [nameInput, toggle, interval]) node.disabled = false;
  if (!pending.has("settings")) {
    if (!nameDirty && document.activeElement !== nameInput && nameInput.value !== organizer) nameInput.value = organizer;
    if (toggle.checked !== Boolean(monitor.enabled)) toggle.checked = Boolean(monitor.enabled);
    const minutes = String(monitor.interval_min);
    if (![...interval.options].some((option) => option.value === minutes)) {
      const option = el("option", "", `${minutes} minutes`);
      option.value = minutes;
      interval.append(option);
    }
    if (interval.value !== minutes) interval.value = minutes;
  }
  const next = $("next-check");
  next.hidden = !monitor.enabled;
  if (monitor.enabled && !checking && parseTime(state.next_check_at)) {
    next.dataset.until = state.next_check_at;
    next.dataset.prefix = "Next check in ";
    next.dataset.done = "Next check any moment...";
    paintCountdown(next);
  } else {
    delete next.dataset.until;
    setText(next, checking ? "Checking now..." : "Next check not scheduled yet");
  }
}

function renderStatusStrip() {
  const signature = JSON.stringify([state.last_check_at, state.health, Boolean(connectionError)]);
  paint("status-strip", signature, () => {
    const date = parseTime(state.last_check_at);
    const time = date ? date.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" }) : "Not checked yet";
    const lights = el("span", "health");
    for (const [key, label] of HEALTH) {
      const item = state.health[key] || {};
      const ok = item.ok === true ? true : item.ok === false ? false : null;
      const light = el("span", `light${ok === true ? " ok" : ok === false ? " bad" : ""}`);
      light.append(el("span", "", label));
      if (ok === false) light.append(el("span", "light-detail", item.detail || "not working"));
      else light.append(el("span", "sr-only", ok ? "working" : "not checked yet"));
      light.title = ok === null ? `${label}: not checked yet` : `${label}: ${item.detail || (ok ? "working" : "not working")}`;
      lights.append(light);
    }
    const nodes = [el("span", "", `Last check: ${time}`), lights];
    if (connectionError) nodes.push(el("span", "status-warning", "Connection lost · showing last known state"));
    return nodes;
  });
}

function renderErrors() {
  const errors = [];
  const add = (message, dismiss, key) => {
    if (!message) return;
    const banner = el("div", "error-banner");
    banner.append(el("p", "", message), button("Dismiss", "quiet", key, dismiss));
    errors.push(banner);
  };
  add(connectionError, () => { connectionError = ""; render(); }, "dismiss-connection");
  add(actionError, () => { actionError = ""; render(); }, "dismiss-action");
  if (state?.last_error !== dismissedServerError) add(state?.last_error, () => { dismissedServerError = state.last_error; render(); }, "dismiss-server");
  // Preserve the live region when the error text has not changed.
  if ($("errors").textContent !== errors.map((node) => node.textContent).join("")) $("errors").replaceChildren(...errors);
}

function statusNodes(status) {
  const group = el("span", "status-group");
  group.append(el("span", `badge tone-${TONES[status.state] || "grey"}`, status.label || "Not checked"));
  if (status.retry_at) group.append(countdown(status.retry_at, "trying again in ", "trying again now..."));
  return group;
}

function selectPerson(id) {
  if (selectedId !== id) stopVoice(false);
  selectedId = id;
  removeConfirmation = null;
  render();
}

function callDisabledReason(person) {
  const alert = state.alerts[person.id];
  const call = state.calls[person.id];
  if (state.config.calls_blocked) return state.config.calls_blocked;
  if (state.config.twilio_ready === false) return "Calls are off: Twilio is not set up.";
  if (!alert) return "Run Check now or Replay first, so there is a message to say.";
  if (!alert.message_native) return "Nothing to say on a call: this check found no alerts.";
  if (person.channel === "none") return "Calls are off for this person (Dashboard only). Use Edit to change that.";
  if (call?.status === "waiting") return "A second call is already scheduled.";
  if (pending.has(`call-${person.id}`) || OPEN_CALL.includes(call?.status)) return "A call is already underway.";
  if (state.checking || pending.has("check")) return "Wait for the check to finish.";
  if (statusOf(person.id).stale) return "This alert is old. Run Check now first.";
  if (pending.has("reset") || pending.has(`remove-${person.id}`)) return "Please wait for the current action to finish.";
  return "";
}

function placeCall(person) {
  primeAudio();
  runAction(`call-${person.id}`, () => api(`/api/call/${encodeURIComponent(person.id)}`, "POST"));
}

function renderNeeds() {
  const rows = state.people.filter((person) => statusOf(person.id).needs_you);
  const bar = $("needs-bar");
  bar.hidden = rows.length === 0;
  const signature = JSON.stringify(rows.map((person) => [person.id, person.name, person.phone, statusOf(person.id).reason, statusOf(person.id).label, Boolean(callDisabledReason(person))]));
  paint("needs-bar", signature, () => {
    if (!rows.length) return [];
    const nodes = [el("p", "needs-title", rows.length === 1 ? "Needs you" : `Needs you · ${rows.length} people`)];
    for (const person of rows) {
      const status = statusOf(person.id);
      const row = el("div", "needs-row");
      const who = el("div", "needs-who");
      who.append(button(person.name, "needs-name", `needs-name-${person.id}`, () => selectPerson(person.id)), el("span", "needs-reason", status.reason || status.label || "Please check on them."));
      const actions = el("div", "needs-actions");
      const phone = String(person.phone || "").replace(/[^\d+]/g, "");
      if (phone) {
        const link = el("a", "tel-link", `Call ${person.name}`);
        link.href = `tel:${phone}`;
        link.title = `Phone ${person.name} yourself at ${phone}`;
        actions.append(link);
      }
      if (!callDisabledReason(person)) {
        const again = button("Call again", "", `needs-call-${person.id}`, () => placeCall(person));
        again.title = "Have Family Watch place the call again";
        actions.append(again);
      }
      row.append(who, actions);
      nodes.push(row);
    }
    return nodes;
  });
}

/* The person who most needs attention is always at the top of the list. */
const URGENCY = { needs_help: 0, no_answer: 1, unconfirmed: 1, act: 2, calling: 2, on_call: 2, safe: 3, watch: 4, check_failed: 5, incomplete: 5, clear: 6, unchecked: 7 };
function byUrgency(people) {
  return people
    .map((person, index) => [URGENCY[statusOf(person.id).state] ?? 7, index, person])
    .sort((a, b) => a[0] - b[0] || a[1] - b[1])
    .map((entry) => entry[2]);
}

function renderList() {
  setText($("family-count"), count(state.people.length, "person", "people"));
  const signature = JSON.stringify([selectedId, state.people.map((person) => [person, state.status[person.id], state.progress[person.id], state.check_errors[person.id], state.alerts[person.id]?.headline_en, languageFor(person).label, flashes.get(person.id) > Date.now()])]);
  paint("family-list", signature, () => {
    const cards = byUrgency(state.people).map((person) => {
      const alert = state.alerts[person.id];
      const status = statusOf(person.id);
      const classes = `person-card${selectedId === person.id ? " selected" : ""}${status.stale ? " stale" : ""}${flashes.get(person.id) > Date.now() ? " safe-flash" : ""}`;
      const card = button("", classes, `person-${person.id}`, () => selectPerson(person.id));
      card.setAttribute("aria-pressed", String(selectedId === person.id));
      const top = el("span", "card-top");
      const identity = el("span", "card-identity");
      identity.append(el("span", "person-name", person.name));
      if (person.relation) identity.append(el("span", "relation", person.relation));
      top.append(identity, statusNodes(status));
      card.append(top, el("span", "person-meta", `${person.city} · ${languageFor(person).label}`), el("span", "card-headline", alert?.headline_en || "Not checked yet. Press Check now or Replay."));
      if (state.progress[person.id]?.text) card.append(progressLine(state.progress[person.id].text, "span"));
      if (state.check_errors[person.id]?.message) card.append(el("span", "card-error", state.check_errors[person.id].message));
      return card;
    });
    if (!cards.length) cards.push(el("p", "person-meta", "Add your first family member"));
    return cards;
  });
}

function whyText(alert) {
  const search = alert.search;
  const timing = alert.timing || {};
  const queries = Array.isArray(search?.queries) ? search.queries : [];
  const parts = [];
  if (search) {
    const results = Number.isFinite(search.results) ? search.results : queries.reduce((sum, query) => sum + (query.count || 0), 0);
    let text = `Tavily: ${count(results, "article")}`;
    if (queries.length) text += ` from ${count(queries.length, "search", "searches")}`;
    if (timing.search_ms > 0) text += ` in ${seconds(timing.search_ms)}`;
    parts.push(text);
    const failed = queries.filter((query) => query.ok === false).length;
    if (failed || search.partial) parts.push(`${count(failed || 1, "search", "searches")} failed`);
  }
  if (timing.claude_ms > 0) parts.push(`Claude: ${seconds(timing.claude_ms)}`);
  else if (alert.origin === "no-results") parts.push("Claude: not needed");
  return parts.join(" · ");
}

function alertNodes(person, alert, language, stale) {
  const body = el("div", `alert-body${stale ? " stale" : ""}`);
  const chips = el("div", "chip-row");
  if (alert.scenario === "airport-fire-2024") chips.append(el("p", "eyebrow", "Historical replay · September 2024"));
  if (["fixture", "cached"].includes(alert.origin)) {
    const saved = el("span", "chip saved", "Saved copy");
    saved.title = alert.origin === "fixture" ? "Built from saved articles, not a live search." : "Reused from an earlier successful run.";
    chips.append(saved);
  }
  if (chips.childElementCount) body.append(chips);
  body.append(el("h3", "headline", alert.headline_en || "No headline"), el("p", "summary", alert.summary_en || ""));

  const why = whyText(alert);
  if (why) {
    const line = el("p", "why");
    line.append(el("strong", "", "Why: "), why);
    body.append(line);
    const queries = Array.isArray(alert.search?.queries) ? alert.search.queries : [];
    if (queries.length) {
      const more = el("details", "searches");
      more.dataset.keep = `searches-${person.id}`;
      const list = el("ul");
      for (const query of queries) {
        const item = el("li", query.ok === false ? "search-failed" : "");
        const facts = [query.ok === false ? "failed" : count(query.count || 0, "article")];
        if (query.ms > 0) facts.push(seconds(query.ms));
        if (query.official) facts.push("official sources only");
        item.textContent = `“${query.q}” · ${facts.join(" · ")}`;
        list.append(item);
      }
      more.append(el("summary", "", "What Tavily searched"), list);
      body.append(more);
    }
  }

  body.append(sourcesSection(alert));  // evidence sits right under the summary, before what they will hear
  if (alert.message_native || alert.message_en) {
    const messages = el("div", "messages");
    for (const [title, message, translated] of [[`What they hear (${language.label})`, alert.message_native, false], ["English translation", alert.message_en, true]]) {
      const box = el("section", `message-box${translated ? " translation" : ""}`);
      const text = el("p", "", message || "No message available.");
      text.lang = translated ? "en" : language.speech_lang;
      box.append(el("h3", "", title), text);
      messages.append(box);
    }
    body.append(messages);
  } else body.append(el("p", "section-hint", "No call message was written, because there is nothing to report."));
  return body;
}

function sourcesSection(alert) {
  const section = el("section", "detail-section sources");
  section.append(el("h3", "", "Sources"));
  const list = el("ul");
  for (const source of alert.sources || []) {
    const item = el("li");
    item.append(sourceLink(source));
    const date = dayText(source.published_date);
    if (date) item.append(el("span", "source-date", ` · ${date}`));
    if (source.official) item.append(el("span", "chip official", "Official"));
    list.append(item);
  }
  section.append(list.childElementCount ? list : el("p", "person-meta", "No sources provided."));
  return section;
}

function timelineSection(person) {
  const section = el("section", "detail-section");
  section.append(el("h3", "", "What happened"));
  const events = state.events.filter((event) => event.person_id === person.id).slice(-12);
  if (!events.length) {
    section.append(el("p", "person-meta", "Nothing yet. Each step of a check and a call will appear here."));
    return section;
  }
  const list = el("ol", "timeline");
  for (const event of events) {
    const item = el("li", `event-${String(event.kind || "note").replace(/[^a-z_]/g, "")}`);
    const time = el("time", "", clock(event.at, true));
    if (parseTime(event.at)) time.dateTime = parseTime(event.at).toISOString();
    item.append(time, el("span", "event-text", event.text || ""));
    list.append(item);
  }
  section.append(list);
  return section;
}

function questionCard(question, language) {
  const card = el("div", "question");
  const head = el("div", "q-head");
  head.append(el("p", "q-asked", question.asked || question.asked_en || "Question not heard"), el("span", "q-meta", [clock(question.at), question.via === "phone" ? "asked on the call" : "asked here"].filter(Boolean).join(" · ")));
  card.append(head);
  if (question.asked_en && question.asked_en !== question.asked) card.append(el("p", "q-en", question.asked_en));
  if (question.status === "pending") {
    card.append(progressLine("Looking for the answer...", "p"));
    return card;
  }
  if (question.answer_native) {
    const native = el("p", "q-answer", question.answer_native);
    native.lang = language.speech_lang;
    card.append(native);
  }
  if (question.answer_en && question.answer_en !== question.answer_native) card.append(el("p", "q-en", question.answer_en));
  const foot = el("div", "q-foot");
  foot.append(question.status === "failed" ? el("span", "q-failed", "No answer found") : el("span", "chip", "Answered"));
  if (question.answer_native && speechAvailable) {
    const key = `question-${question.id}`;
    foot.append(button(speakingKey === key ? "Stop" : "Play", "small", `play-${question.id}`, () => speak(key, question.answer_native, language.speech_lang)));
  }
  for (const source of question.sources || []) {
    const cite = el("span", "q-en");
    cite.append(sourceLink(source));
    foot.append(cite);
  }
  card.append(foot);
  return card;
}

function askSection(person, language) {
  const section = el("section", "detail-section");
  section.append(el("h3", "", `Ask as ${person.name}`), el("p", "section-hint", `Type a question ${person.name} might ask. The answer comes from the same sources, in ${language.label}.`));
  const waiting = pending.has(`ask-${person.id}`);
  const form = el("form", "ask-form");
  const input = el("input");
  input.type = "text";
  input.maxLength = 300;
  input.autocomplete = "off";
  input.placeholder = "Is it safe to stay at home?";
  input.setAttribute("aria-label", `Question to ask as ${person.name}`);
  input.dataset.focus = "ask-input";
  input.value = askDrafts.get(person.id) || "";
  input.addEventListener("input", () => { askDrafts.set(person.id, input.value); });
  input.addEventListener("compositionstart", () => { composing = true; });
  input.addEventListener("compositionend", () => { composing = false; askDrafts.set(person.id, input.value); render(); });
  const submit = el("button", "", waiting ? "Asking..." : "Ask");
  submit.type = "submit";
  submit.dataset.focus = "ask-submit";
  submit.disabled = waiting;
  form.append(input, submit);
  form.addEventListener("submit", (event) => { event.preventDefault(); ask(person); });
  section.append(form);
  if (askErrors.get(person.id)) section.append(el("p", "ask-error", askErrors.get(person.id)));

  const questions = [...(state.questions[person.id] || [])].reverse();
  const list = el("div", "question-list");
  if (waiting && !questions.some((question) => question.status === "pending")) {
    const card = el("div", "question");
    card.append(el("p", "q-asked", askWaiting.get(person.id) || ""), progressLine("Looking for the answer... this can take up to 25 seconds.", "p"));
    list.append(card);
  }
  for (const question of questions) list.append(questionCard(question, language));
  if (list.childElementCount) section.append(list);
  return section;
}

function actionsSection(person, alert, language) {
  const actions = el("div", "detail-actions");
  const row = el("div", "button-row");
  const previewKey = `preview-${person.id}`;
  const preview = button(speakingKey === previewKey ? "Stop" : "Preview voice", "", "preview", () => speak(previewKey, alert.message_native, language.speech_lang));
  preview.disabled = !speechAvailable || !alert?.message_native;
  const reason = callDisabledReason(person);
  const call = button(pending.has(`call-${person.id}`) ? "Calling..." : "Call now", "primary", "call", () => placeCall(person));
  call.disabled = Boolean(reason);
  if (reason) call.setAttribute("aria-describedby", "call-reason");
  const edit = button(editingId === person.id ? "Editing..." : "Edit", "", "edit", () => startEdit(person));
  edit.disabled = editingId === person.id || pending.has(`remove-${person.id}`) || pending.has("reset");
  const remove = button(removeConfirmation === person.id ? "Are you sure? Remove" : "Remove", "quiet danger", "remove", () => {
    if (removeConfirmation !== person.id) { removeConfirmation = person.id; render(); return; }
    runAction(`remove-${person.id}`, async () => {
      await api(`/api/people/${encodeURIComponent(person.id)}`, "DELETE");
      removeConfirmation = null;
      stopVoice(false);
    });
  });
  remove.disabled = pending.has(`remove-${person.id}`) || pending.has("reset") || state.checking || pending.has("check");
  row.append(preview, call, edit, remove);
  if (removeConfirmation === person.id) row.append(button("Cancel", "quiet", "cancel-remove", () => { removeConfirmation = null; render(); }));
  actions.append(row);
  if (reason) {
    const note = el("p", "disabled-reason call-reason", `Call now is off: ${reason}`);
    note.id = "call-reason";
    actions.append(note);
  }
  if (!speechAvailable) actions.append(el("p", "disabled-reason", "Voice preview is unavailable in this browser."));
  else if (alert?.message_native) actions.append(el("p", "disabled-reason", "Preview uses your device’s voice; the phone voice may sound different."));
  return actions;
}

function renderDetail() {
  if (composing) return;
  const person = state.people.find((item) => item.id === selectedId);
  if (!person) {
    paint("detail", "empty", () => {
      const empty = el("div", "detail-empty");
      empty.append(el("p", "eyebrow", "Peace of mind starts here"), el("h2", "", "Add your first family member"), el("p", "", "Choose their city and language. We’ll help you follow nearby danger and reach them with a call they can understand."));
      return [empty];
    });
    return;
  }
  const id = person.id;
  const alert = state.alerts[id];
  const call = state.calls[id];
  const status = statusOf(id);
  const language = languageFor(person);
  const events = state.events.filter((event) => event.person_id === id).slice(-12);
  const signature = JSON.stringify([
    person, alert, call, status, state.progress[id], state.check_errors[id], events, state.questions[id], language,
    state.config.calls_blocked, state.config.twilio_ready, state.checking,
    [...pending].sort(), removeConfirmation, speakingKey, editingId, askErrors.get(id), askWaiting.get(id),
  ]);
  if (signatures.get("detail") === signature) return;
  const open = new Set([...$("detail").querySelectorAll("details[open]")].map((node) => node.dataset.keep));
  paint("detail", signature, () => {
    const heading = el("div", "detail-heading");
    const identity = el("div");
    const meta = [person.relation, person.city, language.label, person.channel === "none" ? "Dashboard only" : ""].filter(Boolean).join(" · ");
    identity.append(el("h2", "", person.name), el("p", "detail-meta", meta));
    heading.append(identity, statusNodes(status));
    const content = [heading];
    if (state.check_errors[id]?.message) {
      const at = clock(state.check_errors[id].at);
      content.push(el("p", "detail-note error", `The last check did not finish for ${person.name}${at ? ` (${at})` : ""}: ${state.check_errors[id].message}`));
    }
    if (call?.error && (!alert || call.alert_id === alert.id)) content.push(el("p", "detail-note error", `Call problem: ${call.error}`));
    if (state.progress[id]?.text) content.push(progressLine(state.progress[id].text, "p"));
    if (alert) {
      if (status.stale) content.push(el("p", "detail-note old", "This alert is old. Run Check now to refresh it before calling."));
      content.push(alertNodes(person, alert, language, status.stale));
    } else content.push(el("p", "summary", "Not checked yet. Press Check now or Replay."));
    content.push(actionsSection(person, alert, language));
    if (alert) content.push(askSection(person, language));
    content.push(timelineSection(person));
    return content;
  });
  for (const node of $("detail").querySelectorAll("details")) if (open.has(node.dataset.keep)) node.open = true;
}

/* ---------- actions ---------- */

async function runAction(key, action, formAction = false) {
  if (pending.has(key)) return;
  pending.add(key);
  actionError = "";
  if (formAction) { $("form-error").hidden = true; $("form-error").textContent = ""; }
  render();
  void refresh();
  try { await action(); }
  catch (error) {
    if (formAction) { $("form-error").textContent = error.message; $("form-error").hidden = false; }
    else actionError = error.message;
  } finally {
    await refresh();
    pending.delete(key);
    render();
  }
}

async function ask(person) {
  const key = `ask-${person.id}`;
  const question = (askDrafts.get(person.id) || "").trim();
  if (!question || pending.has(key)) return;
  pending.add(key);
  askErrors.delete(person.id);
  askWaiting.set(person.id, question);
  askDrafts.delete(person.id);
  stopVoice(false);
  render();
  void refresh();
  try { await api(`/api/ask/${encodeURIComponent(person.id)}`, "POST", { question }); }
  catch (error) {
    askErrors.set(person.id, error.message);
    if (!askDrafts.get(person.id)) askDrafts.set(person.id, question);
  } finally {
    await refresh();
    pending.delete(key);
    askWaiting.delete(person.id);
    render();
  }
}

function saveSettings(body) {
  settingsBusy += 1;
  pending.add("settings");
  settingsChain = settingsChain.then(async () => {
    let saved = false;
    try {
      await api("/api/settings", "PUT", body);
      saved = true;
    } catch (error) { actionError = `Could not save that setting. ${error.message}`; }
    await refresh();
    settingsBusy -= 1;
    if (!settingsBusy) pending.delete("settings");
    if (saved) {
      $("settings-note").textContent = "Saved";
      clearTimeout(settingsNoteTimer);
      settingsNoteTimer = setTimeout(() => { $("settings-note").textContent = ""; }, 2500);
    }
    render();
  });
}

function startEdit(person) {
  editingId = person.id;
  const form = $("person-form");
  for (const key of PERSON_FIELDS) form.elements.namedItem(key).value = person[key] ?? "";
  $("form-error").hidden = true;
  $("add-person").open = true;
  render();
  $("add-person").scrollIntoView({ block: "nearest" });
  form.elements.namedItem("name").focus({ preventScroll: true });
}

function endEdit(close = true) {
  editingId = null;
  $("person-form").reset();
  $("form-error").hidden = true;
  if (close) $("add-person").open = false;
  render();
}

function stopVoice(shouldRender = true) {
  utterance = null;
  speakingKey = null;
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  if (shouldRender) render();
}

function speak(key, text, language) {
  if (speakingKey === key) { stopVoice(); return; }
  stopVoice(false);
  if (!speechAvailable || !text) { render(); return; }
  const speech = new SpeechSynthesisUtterance(text);
  speech.lang = language;
  const voices = window.speechSynthesis.getVoices();
  const tidy = (value) => String(value).toLowerCase().replaceAll("_", "-");
  const voice = voices.find((item) => tidy(item.lang) === tidy(language)) || voices.find((item) => tidy(item.lang).split("-")[0] === tidy(language).split("-")[0]);
  if (voice) speech.voice = voice;
  utterance = speech;
  speakingKey = key;
  speech.onend = () => { if (utterance === speech) { utterance = null; speakingKey = null; render(); } };
  speech.onerror = (event) => {
    if (utterance !== speech) return;
    utterance = null;
    speakingKey = null;
    actionError = `Voice could not play (${event.error || "voice unavailable"}).`;
    render();
  };
  try { window.speechSynthesis.speak(speech); }
  catch { stopVoice(false); actionError = "Voice could not play on this device."; }
  render();
}

function check(scenario) {
  primeAudio();
  askNotificationPermission();
  stopVoice(false);
  const auto_call = $("auto-call").checked;
  runAction("check", () => api("/api/check", "POST", { scenario, auto_call }));
}

/* ---------- wiring ---------- */

$("check-live").addEventListener("click", () => check("live"));
$("check-replay").addEventListener("click", () => check("airport-fire-2024"));
$("reset").addEventListener("click", () => runAction("reset", async () => {
  stopVoice(false);
  await api("/api/reset", "POST");
  flashes.clear();
  askErrors.clear();
  dismissedServerError = null;
}));

$("person-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const body = Object.fromEntries(new FormData(form));
  for (const key of Object.keys(body)) body[key] = String(body[key]).trim();
  const editing = state?.people.find((person) => person.id === editingId);
  if (editing) {
    const changes = {};
    for (const key of PERSON_FIELDS) if (key in body && body[key] !== (editing[key] ?? "")) changes[key] = body[key];
    if (!Object.keys(changes).length) { endEdit(); return; }
    runAction("add", async () => {
      await api(`/api/people/${encodeURIComponent(editing.id)}`, "PATCH", changes);
      stopVoice(false);
      endEdit();
    }, true);
    return;
  }
  runAction("add", async () => {
    const person = await api("/api/people", "POST", body);
    form.reset();
    selectedId = person.id;
    removeConfirmation = null;
    stopVoice(false);
    $("add-person").open = false;
  }, true);
});
$("cancel-edit").addEventListener("click", () => endEdit());
$("add-person").addEventListener("toggle", () => { if (!$("add-person").open && editingId) endEdit(false); });

$("organizer-name").addEventListener("input", () => { nameDirty = true; });
$("organizer-name").addEventListener("keydown", (event) => { if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); event.currentTarget.blur(); } });
$("organizer-name").addEventListener("blur", (event) => {
  if (!state || !nameDirty) return;
  nameDirty = false;
  const value = event.currentTarget.value.trim();
  event.currentTarget.value = value;
  if (value !== state.settings.organizer_name) saveSettings({ organizer_name: value });
});
$("monitor-enabled").addEventListener("change", (event) => saveSettings({ monitor: { enabled: event.currentTarget.checked } }));
$("monitor-interval").addEventListener("change", (event) => saveSettings({ monitor: { interval_min: Number(event.currentTarget.value) } }));

for (const type of ["pointerdown", "keydown"]) document.addEventListener(type, primeAudio, { once: true });
document.addEventListener("visibilitychange", () => {
  if (document.hidden) clearTimeout(pollTimer);
  else void refresh();
});
setInterval(() => { for (const node of document.querySelectorAll("[data-until]")) paintCountdown(node); }, 500);
window.addEventListener("pagehide", () => stopVoice(false));
$("mock-label").hidden = !mockMode;
void refresh();

/* ---------- ?mock=1: the whole contract in memory, no backend ---------- */

function createMockAPI(demo) {
  const languages = {
    es: { label: "Español", speech_lang: "es-US", ask: true },
    vi: { label: "Tiếng Việt", speech_lang: "vi-VN", ask: true },
    ko: { label: "한국어", speech_lang: "ko-KR", ask: true },
    zh: { label: "中文 (普通话)", speech_lang: "zh-CN", ask: true },
    en: { label: "English", speech_lang: "en-US", ask: true },
  };
  const REPLAY = "airport-fire-2024";
  const KINDS = { p_maria: "act", p_tuan: "watch", p_jin: "clear" };
  const LEVEL_LABELS = { act: "Act now", watch: "Watch", clear: "All clear" };
  const mock = {
    people: [
      { id: "p_maria", name: "María", relation: "Grandma", phone: "+17145550123", city: "Rancho Santa Margarita", language: "es", channel: "call" },
      { id: "p_tuan", name: "Tuấn", relation: "Dad", phone: "+17145550124", city: "Westminster", language: "vi", channel: "none" },
      { id: "p_jin", name: "Jin", relation: "Aunt", phone: "+17145550125", city: "Irvine", language: "ko", channel: "none" },
    ],
    alerts: {}, calls: {}, progress: {}, events: [], questions: {},
    health: {
      claude: { ok: true, detail: "Simulated" }, tavily: { ok: true, detail: "Simulated" },
      twilio: { ok: true, detail: "Simulated" }, tunnel: { ok: true, detail: "Simulated" },
    },
    settings: { organizer_name: "", monitor: { enabled: false, interval_min: 30 } },
    next_check_at: null, check_errors: {},
    config: { twilio_ready: true, public_url: "https://family-watch.example", calls_blocked: null, languages },
    checking: false, last_check_at: null, last_error: null,
  };
  const staleIds = new Set();
  const answeredAuto = new Set();
  const manualCalls = {};
  let serial = 0;
  let epoch = 0;

  const iso = (offsetMs = 0) => new Date(Date.now() + offsetMs).toISOString();
  const at = (value) => new Date(value).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const mask = (phone) => `···${String(phone).slice(-4)}`;
  const exists = (id) => mock.people.some((person) => person.id === id);
  const later = (ms, action) => { const started = epoch; setTimeout(() => { if (started === epoch) action(); }, ms); };
  const log = (person_id, kind, text, when = iso()) => { mock.events.push({ at: when, person_id, kind, text }); if (mock.events.length > 300) mock.events.splice(0, mock.events.length - 300); };
  const response = (data, status = 200) => ({ ok: status >= 200 && status < 300, status, json: async () => JSON.parse(JSON.stringify(data)) });
  const fail = (detail, status) => response({ detail }, status);

  const WORDS = {
    es: {
      hello: (name) => `Hola, ${name}.`, caller: (who) => `Te llama Family Watch de parte de ${who}.`, demo: "Este es un mensaje de demostración de Family Watch.",
      act: (city, replay) => `${replay ? "En esta recreación del incendio Airport Fire de septiembre de 2024" : "En este escenario simulado"}, hay una alerta de incendio para ${city}.`,
      watch: (city) => `En este escenario simulado, hay un aviso de humo para ${city}.`,
      clear: (city) => `En este escenario simulado, no se ha informado de ningún peligro en ${city}.`,
      tail: "Consulta las actualizaciones oficiales y sigue las instrucciones de las autoridades locales. Pulsa 2 para indicar a tu familia que estás a salvo. Pulsa 3 si necesitas ayuda. Si tienes una emergencia, llama al 911.",
      answer: "Esta es una respuesta de demostración. Las fuentes de esta alerta no dan más detalles. Sigue las instrucciones de las autoridades locales y, si estás en peligro, llama al 911.",
    },
    vi: {
      hello: (name) => `Chào ${name}.`, caller: (who) => `Family Watch gọi thay mặt ${who}.`, demo: "Đây là tin nhắn minh họa từ Family Watch.",
      act: (city, replay) => `${replay ? "Trong tình huống tái hiện vụ cháy Airport Fire tháng 9 năm 2024" : "Trong tình huống mô phỏng này"}, có cảnh báo cháy tại ${city}.`,
      watch: (city) => `Trong tình huống mô phỏng này, có cảnh báo khói tại ${city}.`,
      clear: (city) => `Trong tình huống mô phỏng này, chưa có báo cáo nguy hiểm tại ${city}.`,
      tail: "Hãy theo dõi thông tin chính thức và hướng dẫn của chính quyền địa phương. Nhấn phím 2 để báo cho gia đình rằng bạn an toàn. Nhấn phím 3 nếu bạn cần giúp đỡ. Nếu có trường hợp khẩn cấp, hãy gọi 911.",
      answer: "Đây là câu trả lời minh họa. Các nguồn tin của cảnh báo này không có thêm chi tiết. Hãy làm theo hướng dẫn của chính quyền địa phương và gọi 911 nếu gặp nguy hiểm.",
    },
    ko: {
      hello: (name) => `안녕하세요, ${name}님.`, caller: (who) => `${who}님을 대신해 Family Watch에서 전화드립니다.`, demo: "Family Watch의 시연 메시지입니다.",
      act: (city, replay) => `${replay ? "2024년 9월 Airport Fire 산불을 재현한 이 상황에서는" : "이 가상 상황에서는"} ${city}에 화재 경보가 있습니다.`,
      watch: (city) => `이 가상 상황에서는 ${city}에 연기 주의보가 있습니다.`,
      clear: (city) => `이 가상 상황에서는 ${city}에 보고된 위험이 없습니다.`,
      tail: "공식 안내를 계속 확인하고 지역 당국의 지시를 따르세요. 가족에게 안전하다고 알리려면 2번을 누르세요. 도움이 필요하시면 3번을 누르세요. 긴급 상황에서는 911에 전화하세요.",
      answer: "시연용 답변입니다. 이 알림의 출처에는 추가 정보가 없습니다. 지역 당국의 안내를 따르시고, 위험하면 911에 전화하세요.",
    },
    zh: {
      hello: (name) => `${name}，您好。`, caller: (who) => `这是 Family Watch 代${who}打来的电话。`, demo: "这是 Family Watch 的演示消息。",
      act: (city, replay) => `${replay ? "在这次对 2024 年 9 月 Airport Fire 山火的重现中" : "在这个模拟场景中"}，${city}有火灾警报。`,
      watch: (city) => `在这个模拟场景中，${city}有烟雾提示。`,
      clear: (city) => `在这个模拟场景中，${city}没有报告危险。`,
      tail: "请继续关注官方消息，并遵循当地政府的指示。按 2 告诉家人您很安全。如果需要帮助，请按 3。如遇紧急情况，请拨打 911。",
      answer: "这是演示回答。此警报的来源没有更多细节。请遵循当地政府的指示，如有危险，请拨打 911。",
    },
    en: {
      hello: (name) => `Hello, ${name}.`, caller: (who) => `This is Family Watch, calling for ${who}.`, demo: "This is a Family Watch demonstration.",
      act: (city, replay) => `${replay ? "In this replay of the September 2024 Airport Fire" : "In this simulated scenario"}, there is a fire alert for ${city}.`,
      watch: (city) => `In this simulated scenario, there is a smoke advisory for ${city}.`,
      clear: (city) => `In this simulated scenario, there is no reported danger in ${city}.`,
      tail: "Check official updates and follow local authorities’ instructions. Press 2 to let your family know you are safe. Press 3 if you need help. If you have an emergency, call 911.",
      answer: "This is a demonstration answer. The sources for this alert give no further details. Follow instructions from local authorities, and call 911 if you are in danger.",
    },
  };
  const kindOf = (person) => KINDS[person.id] || "none";
  const articleCount = (person) => ({ act: 12, watch: 8, clear: 5, none: 0 })[kindOf(person)];

  function message(code, person, kind, replay) {
    const words = WORDS[code] || WORDS.en;
    const who = mock.settings.organizer_name;
    return [words.hello(person.name), who ? words.caller(who) : "", words.demo, words[kind](person.city, replay), words.tail].filter(Boolean).join(" ");
  }

  function makeAlert(person, scenario, when = iso()) {
    const kind = kindOf(person);
    const replay = scenario === REPLAY;
    const day = replay ? "2024-09-10" : when.slice(0, 10);
    const results = articleCount(person);
    const share = [Math.ceil(results * 0.45), Math.floor(results * 0.3)];
    const base = {
      id: `a_mock_${++serial}`, person_id: person.id, created_at: when, checked_at: when, scenario,
      scenario_label: replay ? "Replay: Airport Fire, Sept 2024" : "Live check",
      origin: kind === "none" ? "no-results" : replay ? "fixture" : "live",
      search: {
        queries: [
          { q: `${person.city} California fire evacuation`, ok: true, count: share[0], ms: 1180, official: false },
          { q: `${person.city} emergency alert smoke outage road closure`, ok: true, count: share[1], ms: 1320, official: false },
          { q: `${person.city} official emergency information`, ok: true, count: results - share[0] - share[1], ms: 1400, official: true },
        ],
        results, partial: false,
      },
      timing: { search_ms: 1400, claude_ms: kind === "none" ? 0 : 1800 },
    };
    const official = { title: "Orange County Fire Authority · official information", url: "https://www.ocfa.org/", published_date: day, official: true };
    const calfire = { title: "CAL FIRE · incident information", url: "https://www.fire.ca.gov/incidents", published_date: day, official: true };
    const air = { title: "South Coast AQMD · air quality advisories", url: "https://www.aqmd.gov/", published_date: day, official: true };
    const news = { title: "Local news coverage (simulated listing)", url: "https://www.ocregister.com/", published_date: day, official: false };
    if (kind === "none") {
      return { ...base, level: "clear", hazard: "none", headline_en: `No alerts found near ${person.city}`, summary_en: "The searches found no recent articles about danger near this city, so no call message was written.", message_native: "", message_en: "", sources: [] };
    }
    const text = {
      act: { hazard: "fire", headline: `${replay ? "Airport Fire alert" : "Fire alert"} near ${person.city}`, summary: `A simulated fire alert${replay ? " from the Airport Fire replay" : ""}. Review official updates with ${person.name} and help them follow local authorities’ instructions.`, sources: [official, calfire, news] },
      watch: { hazard: "smoke", headline: `Smoke advisory for ${person.city}`, summary: `A simulated smoke advisory. Keep in touch with ${person.name} and check official local updates.`, sources: [air, news] },
      clear: { hazard: "none", headline: `No reported danger in ${person.city}`, summary: "The articles found report no danger for this city in this simulated check. Conditions can change, so keep following official updates.", sources: [official] },
    }[kind];
    return { ...base, level: kind, hazard: text.hazard, headline_en: text.headline, summary_en: text.summary, message_native: message(person.language, person, kind, replay), message_en: message("en", person, kind, replay), sources: text.sources };
  }

  function statusFor(person) {
    const alert = mock.alerts[person.id];
    const failure = mock.check_errors[person.id];
    const status = { state: "unchecked", label: "Not checked", at: null, needs_you: false, stale: Boolean(alert) && (staleIds.has(person.id) || Boolean(failure)), retry_at: null, reason: "" };
    const set = (state, label, when) => Object.assign(status, { state, label, at: when });
    if (!alert) {
      if (failure) set("check_failed", `Check failed · ${at(failure.at)}`, failure.at);
      return status;
    }
    const call = mock.calls[person.id]?.alert_id === alert.id ? mock.calls[person.id] : null;
    if (call) {
      const when = call.outcome_at || call.updated_at;
      if (call.status === "queued" || call.status === "ringing") set("calling", call.attempt > 1 ? "Calling again..." : "Calling...", when);
      else if (call.status === "in-progress") set("on_call", "On the call", when);
      else if (call.status === "waiting") { set("no_answer", `No answer at ${at(when)}`, when); status.retry_at = call.retry_at; }
      else if (call.safe) set("safe", `Safe · pressed 2 at ${at(when)}`, when);
      else if (call.help) { set("needs_help", `Needs help · pressed 3 at ${at(when)}`, when); status.needs_you = true; status.reason = "Pressed 3 on the call: needs help."; }
      else if (call.status === "completed") { set("unconfirmed", `Did not confirm · ${at(when)}`, when); status.needs_you = call.final; status.reason = "Answered but did not press a key."; }
      else { set("no_answer", `No answer · tried ${call.attempt === 1 ? "once" : "twice"}, last at ${at(when)}`, when); status.needs_you = call.final; status.reason = `No answer after ${call.attempt === 1 ? "one call" : "two calls"} about “${alert.headline_en}”.`; }
      return status;
    }
    if (alert.origin === "no-results") return set("clear", `No alerts found · ${at(alert.checked_at)}`, alert.checked_at);
    return set(alert.level, `${LEVEL_LABELS[alert.level]} · ${at(alert.checked_at)}`, alert.checked_at);
  }

  function snapshot() {
    const status = {};
    for (const person of mock.people) status[person.id] = statusFor(person);
    return { ...mock, status, events: mock.events.slice(-100) };
  }

  function dial(call, person, outcome) {
    const live = () => mock.calls[person.id] === call && exists(person.id);
    const set = (status) => { call.status = status; call.updated_at = iso(); };
    log(person.id, "call", `Calling ${mask(person.phone)}${call.attempt > 1 ? " (second try)" : ""}`);
    later(900, () => { if (live()) set("ringing"); });
    if (outcome === "no_answer") {
      later(4200, () => {
        if (!live()) return;
        call.outcome_at = iso();
        if (call.attempt === 1) {
          set("waiting");
          call.retry_at = iso(20000);
          log(person.id, "call", "No answer");
          log(person.id, "retry", "Trying again in 20 seconds");
          later(20000, () => {
            if (!live()) return;
            call.attempt = 2;
            call.retry_at = null;
            set("queued");
            dial(call, person, "no_answer");
          });
        } else {
          set("no-answer");
          call.final = true;
          log(person.id, "call", "No answer on the second try");
          log(person.id, "needs_you", `No answer after two calls. Please phone ${person.name}.`);
        }
      });
      return;
    }
    later(2200, () => { if (live()) { set("in-progress"); call.plays = 1; log(person.id, "call", "Answered"); } });
    later(4600, () => {
      if (!live()) return;
      set("completed");
      call.final = true;
      call.outcome_at = iso();
      if (outcome === "safe") {
        call.digits = ["2"];
        call.safe = true;
        if (call.auto) answeredAuto.add(person.id);
        log(person.id, "key", "Pressed 2: safe");
      } else {
        call.digits = ["3"];
        call.help = true;
        log(person.id, "key", "Pressed 3: needs help");
        log(person.id, "needs_you", `${person.name} asked for help. Please phone ${person.name}.`);
      }
    });
  }

  function startCall(person, auto) {
    let outcome = "safe";
    if (!auto) {
      manualCalls[person.id] = (manualCalls[person.id] || 0) + 1;
      outcome = ["safe", "no_answer", "needs_help"][(manualCalls[person.id] - 1) % 3];
    }
    const now = iso();
    const call = { id: `c_mock_${++serial}`, person_id: person.id, alert_id: mock.alerts[person.id].id, sid: `CA_mock_${serial}`, status: "queued", digits: [], safe: false, help: false, attempt: 1, plays: 0, retry_at: null, final: false, auto, outcome_at: null, created_at: now, updated_at: now, error: null };
    mock.calls[person.id] = call;
    dial(call, person, outcome);
    return call;
  }

  function runCheck(scenario, autoCall, monitor = false) {
    mock.checking = true;
    mock.last_error = null;
    const people = [...mock.people];
    const label = scenario === REPLAY ? "Replay of the Airport Fire" : monitor ? "Automatic check" : "Check";
    people.forEach((person, index) => {
      const lag = index * 250;
      const id = person.id;
      const results = articleCount(person);
      const keep = monitor && mock.alerts[id]?.scenario === scenario;
      const step = (name, text) => { if (exists(id)) mock.progress[id] = { step: name, text }; };
      step("queued", "Waiting to start");
      log(id, "check", `${label} started`);
      later(150 + lag, () => step("searching", `Tavily: searching near ${person.city}`));
      later(1550 + lag, () => {
        if (!exists(id)) return;
        log(id, "search", `Tavily: ${count(results, "article")} from 3 searches in 1.4 s`);
        if (keep) step("done", "Same articles as last time: alert kept");
        else if (results) step("assessing", `Claude: reading ${count(results, "article")}, writing the call in ${languages[person.language]?.label || person.language}`);
        else step("done", "No alerts found");
      });
      later(3350 + lag, () => {
        if (!exists(id)) return;
        delete mock.check_errors[id];
        staleIds.delete(id);
        if (keep) {
          mock.alerts[id].checked_at = iso();
          log(id, "assess", "Same articles as last time: alert kept, Claude not needed");
          return;
        }
        const alert = makeAlert(person, scenario);
        mock.alerts[id] = alert;
        if (!results) { log(id, "assess", "No alerts found. Claude was not needed."); return; }
        log(id, "assess", `Claude cited ${alert.sources.length} of ${results} in 1.8 s: ${LEVEL_LABELS[alert.level]}`);
        const willCall = autoCall && alert.level === "act" && person.channel === "call" && !(monitor && answeredAuto.has(id));
        step(willCall ? "calling" : "done", willCall ? "Calling" : "Done");
      });
    });
    later(3600 + people.length * 250, () => {
      mock.checking = false;
      mock.progress = {};
      mock.last_check_at = iso();
      if (!autoCall) return;
      for (const person of people) {
        const alert = mock.alerts[person.id];
        if (!exists(person.id) || alert?.level !== "act" || person.channel !== "call" || OPEN_CALL.includes(mock.calls[person.id]?.status)) continue;
        if (monitor && answeredAuto.has(person.id)) { log(person.id, "call", "Already confirmed safe for this alert: not calling again"); continue; }
        startCall(person, true);
      }
    });
  }

  function cleanPerson(body, partial) {
    const errors = [];
    const out = {};
    for (const key of PERSON_FIELDS) {
      if (!(key in body)) { if (!partial && key !== "relation") errors.push({ msg: `${key} is required` }); continue; }
      out[key] = String(body[key] ?? "").trim();
    }
    if ("name" in out && !out.name) errors.push({ msg: "Name is required" });
    if ("city" in out && out.city.length < 2) errors.push({ msg: "City is required" });
    if ("phone" in out) {
      const digits = out.phone.replace(/[\s().-]/g, "");
      out.phone = /^\d{10}$/.test(digits) ? `+1${digits}` : /^1\d{10}$/.test(digits) ? `+${digits}` : digits;
      if (!/^\+[1-9]\d{7,14}$/.test(out.phone)) errors.push({ msg: "Use a phone number with country code, such as +17145550123" });
    }
    if ("language" in out && !languages[out.language]) errors.push({ msg: "Choose a supported language" });
    if ("channel" in out && !["call", "none"].includes(out.channel)) errors.push({ msg: "Choose Call or Dashboard only" });
    return { errors, out };
  }

  function seed(scenario, minutesAgo) {
    const when = iso(-minutesAgo * 60000);
    for (const person of mock.people) {
      const results = articleCount(person);
      mock.alerts[person.id] = makeAlert(person, scenario, when);
      log(person.id, "check", "Replay of the Airport Fire started", iso(-minutesAgo * 60000 - 4000));
      log(person.id, "search", `Tavily: ${count(results, "article")} from 3 searches in 1.4 s`, iso(-minutesAgo * 60000 - 2000));
      log(person.id, "assess", `Claude cited ${mock.alerts[person.id].sources.length} of ${results} in 1.8 s: ${LEVEL_LABELS[mock.alerts[person.id].level]}`, when);
    }
    mock.last_check_at = when;
  }

  if (demo === "check") setTimeout(() => runCheck(REPLAY, true), 400);
  if (demo === "blocked") {
    seed(REPLAY, 2);
    mock.config.calls_blocked = "Calls are paused: the tunnel is not running, so Twilio cannot reach this computer.";
    mock.health.tunnel = { ok: false, detail: "not running" };
  }
  if (demo === "needs" || demo === "retry") {
    seed(REPLAY, 9);
    const maria = mock.people[0];
    const ended = iso(demo === "needs" ? -3 * 60000 : -5000);
    const call = { id: `c_mock_${++serial}`, person_id: maria.id, alert_id: mock.alerts[maria.id].id, sid: `CA_mock_${serial}`, status: "no-answer", digits: [], safe: false, help: false, attempt: 2, plays: 0, retry_at: null, final: true, auto: true, outcome_at: ended, created_at: iso(-8 * 60000), updated_at: ended, error: null };
    mock.calls[maria.id] = call;
    manualCalls[maria.id] = 1;
    log(maria.id, "call", `Calling ${mask(maria.phone)}`, iso(-8 * 60000));
    log(maria.id, "call", "No answer", iso(-7.5 * 60000));
    if (demo === "retry") {
      Object.assign(call, { status: "waiting", attempt: 1, final: false, retry_at: iso(100000) });
      log(maria.id, "retry", "Trying again in 2 minutes", ended);
      later(100000, () => { if (mock.calls[maria.id] !== call) return; call.attempt = 2; call.retry_at = null; call.status = "queued"; dial(call, maria, "no_answer"); });
    } else {
      log(maria.id, "retry", "Trying again in 2 minutes", iso(-7.5 * 60000));
      log(maria.id, "call", `Calling ${mask(maria.phone)} (second try)`, iso(-5.5 * 60000));
      log(maria.id, "call", "No answer on the second try", ended);
      log(maria.id, "needs_you", `No answer after two calls. Please phone ${maria.name}.`, ended);
      mock.check_errors.p_jin = { message: "Tavily search failed: request timed out. Showing the last alert.", at: iso(-60000) };
      log("p_jin", "error", "Tavily search failed: request timed out", iso(-60000));
      mock.health.tavily = { ok: false, detail: "last search timed out" };
      mock.health.tunnel = { ok: null, detail: "" };
      mock.questions[maria.id] = [{ id: `q_mock_${++serial}`, at: iso(-6 * 60000), via: "dashboard", asked: "¿Tengo que salir de mi casa?", asked_en: "Do I have to leave my house?", answer_native: WORDS.es.answer, answer_en: WORDS.en.answer, sources: [{ title: "Orange County Fire Authority", url: "https://www.ocfa.org/" }], status: "answered" }];
      log(maria.id, "question", "Asked here: ¿Tengo que salir de mi casa?", iso(-6 * 60000));
    }
    mock.events.sort((a, b) => a.at.localeCompare(b.at));
  }

  setInterval(() => {
    const { monitor } = mock.settings;
    if (!monitor.enabled || !mock.next_check_at || mock.checking || !mock.people.length || Date.now() < Date.parse(mock.next_check_at)) return;
    mock.next_check_at = iso(monitor.interval_min * 60000);
    runCheck("live", true, true);
  }, 1000);

  return async (path, options = {}) => {
    const method = options.method || "GET";
    const body = options.body ? JSON.parse(options.body) : {};
    const [, , resource, rawId] = path.split("/");
    const id = rawId ? decodeURIComponent(rawId) : null;
    const person = id ? mock.people.find((item) => item.id === id) : null;
    if (path === "/api/state" && method === "GET") return response(snapshot());

    if (path === "/api/people" && method === "POST") {
      const { errors, out } = cleanPerson(body, false);
      if (errors.length) return fail(errors, 422);
      if (mock.people.some((item) => item.phone === out.phone && item.name.toLowerCase() === out.name.toLowerCase())) return fail(`${out.name} is already on your list with that phone number.`, 409);
      const added = { relation: "", ...out, id: `p_mock_${++serial}` };
      mock.people.push(added);
      return response(added, 201);
    }
    if (resource === "people" && id) {
      if (!person) return fail("That person is no longer on your list.", 404);
      if (method === "PATCH") {
        const { errors, out } = cleanPerson(body, true);
        if (errors.length) return fail(errors, 422);
        const moved = ("city" in out && out.city !== person.city) || ("language" in out && out.language !== person.language);
        Object.assign(person, out);
        if (moved) {
          delete mock.alerts[id]; delete mock.calls[id]; delete mock.questions[id]; delete mock.check_errors[id];
          staleIds.delete(id);
          log(id, "check", "City or language changed: the old alert was removed");
        }
        return response(person);
      }
      if (method === "DELETE") {
        mock.people = mock.people.filter((item) => item.id !== id);
        for (const key of ["alerts", "calls", "progress", "questions", "check_errors"]) delete mock[key][id];
        return response({ ok: true });
      }
    }
    if (path === "/api/reset" && method === "POST") {
      epoch += 1;
      Object.assign(mock, { alerts: {}, calls: {}, progress: {}, events: [], questions: {}, check_errors: {}, checking: false, last_check_at: null, last_error: null });
      mock.health.tavily = { ok: true, detail: "Simulated" };
      mock.health.tunnel = { ok: true, detail: "Simulated" };
      staleIds.clear();
      answeredAuto.clear();
      for (const key of Object.keys(manualCalls)) delete manualCalls[key];
      return response({ ok: true });
    }
    if (path === "/api/check" && method === "POST") {
      if (mock.checking) return fail("A check is already running.", 409);
      if (!mock.people.length) return fail("Add a family member before checking.", 400);
      runCheck(body.scenario === REPLAY ? REPLAY : "live", Boolean(body.auto_call));
      return response({ started: true }, 202);
    }
    if (resource === "call" && method === "POST") {
      if (!person) return fail("That person is no longer on your list.", 404);
      if (mock.config.calls_blocked) return fail(mock.config.calls_blocked, 503);
      if (mock.checking) return fail("Wait for the check to finish.", 409);
      if (!mock.alerts[id]) return fail("Run a check before calling.", 409);
      if (!mock.alerts[id].message_native) return fail("There is nothing to say on a call for this alert.", 409);
      if (person.channel === "none") return fail("This person is Dashboard only.", 409);
      if (OPEN_CALL.includes(mock.calls[id]?.status)) return fail("A call is already open for this person.", 409);
      return response(startCall(person, false));
    }
    if (path === "/api/settings" && method === "PUT") {
      if (typeof body.organizer_name === "string") mock.settings.organizer_name = body.organizer_name.trim().slice(0, 60);
      if (body.monitor) {
        const monitor = mock.settings.monitor;
        if (typeof body.monitor.enabled === "boolean") monitor.enabled = body.monitor.enabled;
        if (Number.isFinite(body.monitor.interval_min)) monitor.interval_min = Math.min(60, Math.max(1, Math.round(body.monitor.interval_min)));
        mock.next_check_at = monitor.enabled ? iso(monitor.interval_min * 60000) : null;
      }
      return response(mock.settings);
    }
    if (resource === "ask" && method === "POST") {
      if (!person) return fail("That person is no longer on your list.", 404);
      if (!mock.alerts[id]) return fail("Run a check before asking a question.", 409);
      const asked = String(body.question || "").trim();
      if (!asked) return fail([{ msg: "Type a question first" }], 422);
      const question = { id: `q_mock_${++serial}`, at: iso(), via: "dashboard", asked, asked_en: asked, answer_native: "", answer_en: "", sources: [], status: "pending" };
      (mock.questions[id] ||= []).push(question);
      log(id, "question", `Asked here: ${asked}`);
      const started = epoch;
      await new Promise((resolve) => setTimeout(resolve, 2200));
      if (started !== epoch || !exists(id)) return fail("The question was cancelled.", 409);
      const words = WORDS[person.language] || WORDS.en;
      Object.assign(question, { answer_native: words.answer, answer_en: WORDS.en.answer, sources: (mock.alerts[id]?.sources || []).slice(0, 1).map(({ title, url }) => ({ title, url })), status: "answered" });
      log(id, "question", "Answered from the alert’s sources");
      return response(question);
    }
    return fail("Mock endpoint not found.", 404);
  };
}
