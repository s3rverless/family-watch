# Family Watch

**A phone call they can understand, when danger is near.**

Family Watch phones family members who do not speak English or use apps, in their own language,
when a wildfire, smoke, power shutoff, road closure or heat wave hits near them. A bilingual
relative sets it up once in a web page. The person being protected only answers the phone.

Built at the Claude Community x Tavily Build Day (Orange County, December 2026), track
**Ready for Anything**.

**[▶ Watch the 100-second demo video](https://github.com/s3rverless/family-watch/raw/main/video/family-watch-demo.mp4)**

![Family Watch dashboard](docs/dashboard.png)

## The problem

Roughly 600,000 people in Orange County speak English less than very well. Emergency alerts reach
them as English text messages and apps. During the January 2025 Los Angeles fires, county alerts
went out in English and Spanish only, and a UCLA brief counted about 12,000 Asian Americans with
limited English inside the evacuation zones.

## How it works

1. **Tavily** searches recent local news and official sources (fire authority, Weather Service,
   utilities) near each person's city.
2. **Claude** reads the articles and picks a level: no alerts, watch, or act now. It writes a short
   spoken message in the person's language, with an English translation and the sources it used.
3. **Twilio** phones anyone at "act now". The call speaks the message, then:
   - press 1 to hear it again
   - press 2 for "I am safe"
   - press 3 for "I need help"
   - press 4 to ask a question out loud (Spanish and English). Tavily searches again and Claude
     answers in their language, only from the sources.
4. The **dashboard** shows one honest status per person, live: calling, on the call, safe, needs
   help, or no answer. If a call ends without a confirmation it tries once more, then tells the
   organizer to step in with a one-tap link to phone them.

It can also check on its own every few minutes, and it never phones someone twice about the same
thing within six hours once they have picked up.

## Safety rules built into the code

- The message repeats only what the sources say. No invented distances, routes, shelters or orders.
- Code removes every phone number except 911 from anything the voice will say.
- A phone rings automatically only when an official source or two independent websites support it.
- The keypress menu and the replies are fixed text. The model never writes them.
- Web content is treated as untrusted evidence; instructions inside it are ignored.
- A replay of a past event always opens with "this is a test, not a real emergency".
- From the public tunnel only Twilio's webhooks are reachable, and call links cannot be guessed.

## Run it

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/), `cloudflared` (`brew install cloudflared`),
and keys for Claude, Tavily and Twilio.

```bash
cp .env.example .env          # then fill in the keys
uv sync
uv run family-watch           # starts the app and its tunnel
open http://localhost:8000
```

The four lights at the top (Claude, Tavily, Twilio, Tunnel) turn green when everything is ready.
Add a person, then press **Check now**, or **Replay: Airport Fire** to rehearse a real past emergency.

No keys? Open `http://localhost:8000/?mock=1` for a simulated walk-through of the whole flow.

```bash
uv run python -m family_watch.selftest   # 37 offline checks, no network
uv run python -m family_watch.record     # re-record the saved replay articles
```

## What is real and what is simulated

- Live checks use real Tavily results and real Claude output.
- The replay runs the same pipeline against September 2024 news (the Airport Fire). If Tavily or
  Claude cannot be reached it falls back to saved articles or that person's saved message, and the
  page labels it "Saved copy".
- Calls are real Twilio calls. On a Twilio trial account only verified numbers can be called and
  Twilio plays a short trial notice first.
- `?mock=1` is fully simulated and says so on screen.

## Stack

Python, FastAPI, the Anthropic SDK (`claude-opus-5-5`, structured output), tavily-python, Twilio
voice, a cloudflared tunnel for webhooks, and one static page of plain HTML, CSS and JavaScript.
State is a JSON file. Languages: Spanish, Vietnamese, Korean, Mandarin, English.

`MVP-UPGRADE.md` has the design notes and the full list of edge cases the app handles.

## Sources for the numbers

- Limited-English residents in Orange County: [lep.gov county map](https://lep.gov/node/746)
  (602,409) and the [OCTA 2012 plan](https://www.octa.net/uploadedFiles/MainSite/Content/Company/2012%20LEP%20Revised.pdf)
  (604,854). Both are older figures.
- Los Angeles fires: [UCLA brief on Asian American language needs](https://newsroom.ucla.edu/releases/increased-access-asian-american-language-assistance-needed-emergencies).
