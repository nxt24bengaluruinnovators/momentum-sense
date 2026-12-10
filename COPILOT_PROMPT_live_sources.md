# Prompt for GitHub Copilot (Agent mode): add live signal sources to Momentum Sense

> Paste everything below the line into Copilot Chat in **Agent mode**, with the `momentum-sense` repo open.
> Tip: ask Copilot to do it phase by phase ("Do Phase 1 only, then stop and show me the diff").

---

## Context

You are working in the `momentum-sense` repository, a Python 3.10+ app (standard library only in the core) for
**Roast Republic**, an Indian café chain with 860 stores and a 1.2M-member loyalty program. It senses competitor and
cultural signals, recommends a costed play from the client's approved action library (or a justified "do nothing"),
enforces 34 guardrails in code, keeps drafts locked until a named person approves them, and learns from measured
outcomes (simulated outcomes are labelled and down-weighted).

Competitors watched: Starbucks India, Cafe Coffee Day (CCD), Third Wave Coffee, Chaayos, Chai Sutta Bar,
Zepto Cafe, Chai Point (aliases in `momentum_sense/domain.py: COMPETITOR_ALIASES`).
Metros: from `World.metros` (Delhi NCR, Mumbai, Bengaluru, Hyderabad, Chennai, Pune, Kolkata, Ahmedabad, ...).

Today the app runs in **replay mode**: `World._messages()` loads 66 competitor emails, SMS and WhatsApp messages from
`data/rr/signals.json`; `SignalBuilder.build(until)` (in `momentum_sense/agents/signals.py`) groups them by `offer_id`
into signals with Tier 1 evidence, attaches poster reads from `PosterReader` (`agents/vision.py`), and
`MomentumSense.sense()` (in `pipeline.py`) advances a replay clock one day at a time and re-decides pending
recommendations. Everything downstream (`classify.py`, `relevance.py`, `decision.py`, `drafting.py`, `learning.py`)
consumes the signal dict produced by `SignalBuilder`, so live data must produce **exactly the same signal shape**.

A normalized message in `World.messages` has these keys:
`id, channel, brand, received_at (tz-aware datetime, IST), subject, text, sender, language, metros (list[str]),
offer_id, poster_id, provenance`.

## Non-negotiable: do not break the replay demo

The replay demo on the raw data pack (`data/rr/`, `data/posters/`) is our **safety net for judging day**. Live sources are
an add-on that can be switched off at any time. Follow these rules in every phase:

1. **Replay stays the default.** With no new `.env` settings, the app must behave byte for byte as it does today:
   same signals, same recommendations, same costs, same drafts, same UI. `python3 run.py demo` output must not change.
2. **Additive changes only.** Put new code in new files (`momentum_sense/sources/`, new tests, new UI tab). In
   existing files, only add small, clearly marked hooks (`# LIVE HOOK`) that do nothing when
   `SENSING_MODE=replay`. Do not rename, move or change the signature or behaviour of any existing function, class,
   API route, JSON field or data file. Never edit or overwrite anything in `data/rr/` or `data/posters/`.
3. **Live data is kept separate.** Store live items in their own table (`live_items`) and their own folders
   (`data/live_media/`). Signal IDs from live data always start with `SIG-LIVE-`, so they can never collide with
   replay signals.
4. **Automatic fallback.** In `live` or `hybrid` mode, if every enabled source fails, or a poll returns zero usable
   items, or no source is configured:
   - keep running on the replay data;
   - show a yellow banner in the UI: "Live sources unavailable, showing replay data";
   - log a `live_fallback` event.
   The app must never crash, hang or show an empty feed because of a live source. Each adapter call has a timeout
   and is wrapped in try/except.
5. **One-click switch in the UI.** A "Data: Replay / Hybrid / Live" selector in the header changes the mode at runtime
   (`POST /api/mode`) without a restart. Switching back to Replay restores the exact replay state.
6. **Kill switch.** `LIVE_ENABLED=false` in `.env` (the default) disables all live code paths, including the
   background poller. `SENSING_MODE=live` with `LIVE_ENABLED=false` falls back to replay with the banner.
7. **Prove it with a regression test.** Before changing anything, add `tests/test_replay_snapshot.py`. It runs the full
   replay to the dataset's "now" and saves a golden snapshot to `tests/fixtures/replay_snapshot.json`:
   - for every signal: `signal id`, `trigger_id`, `action_id`, `cost total` and `net value`;
   - the decision counts;
   - the draft texts after approving SIG-TW01, SIG-S-HARVEST and SIG-CS02.

   After every phase, this test and the existing 15 tests must pass unchanged. If a snapshot differs, fix the code,
   never the snapshot.
8. **Work on a branch** (`feature/live-sources`) with one commit per phase, so any phase can be reverted on its own.

## Goal

Add **live sources** so the same pipeline can run on real, current data from public media, APIs and MCP servers, with
three modes set by `SENSING_MODE` in `.env`:
- `replay` (default, unchanged): today's behaviour. All existing tests must still pass.
- `live`: only live sources; the clock is the real current time in IST.
- `hybrid`: replay data plus live items (for demos).

## Phase 1: source framework

1. Create package `momentum_sense/sources/` with:
   - `base.py`: a `SourceAdapter` base class with `name: str`, `kind: str` ("email" | "social" | "video" | "news" |
     "image" | "mcp"), `enabled() -> bool` (true only when its settings are present), and
     `fetch(since: datetime) -> list[RawItem]`. Define `RawItem` as a dataclass with:
     `id, source, channel, url, author, published_at (tz-aware), title, text, image_urls: list[str], language,
     raw: dict`.
   - `registry.py`: builds the list of enabled adapters from config; one adapter failing must never stop the others.
   - `normalize.py`: converts a `RawItem` into the `World.messages` shape:
     - **Brand attribution**: match `COMPETITOR_ALIASES` with word boundaries (case-insensitive, also in Hindi script
       where an alias is common, e.g. "स्टारबक्स"). Items matching no competitor and no watch topic are dropped and
       counted as `filtered_out`.
     - **Metros**: detect metro and city names (including "Bangalore", "Bombay", "Gurgaon", "Noida" mapped to the
       metro keys in `World.metros`).
     - `language`: "English", "Hindi" or "Hinglish" by a simple Devanagari-ratio heuristic.
     - `provenance`: `"LIVE:<source>"`; `offer_id=None`; `poster_id` set when the item has an image (see Phase 3).
     - **Evidence tier (R08)**: Tier 1 = the competitor's own channel (an email from a competitor domain, the
       competitor's official Instagram, YouTube or X account, or its website); Tier 2 = news publishers; Tier 3 =
       posts by users (Reddit, comments). Put the tier on the message as `tier`.
     - **PII**: never store personal email addresses or user handles of private people; hash usernames
       (`sha256[:10]`). Keep official brand handles as they are.
2. Add a `live_items` table to `store.py` (`id TEXT PRIMARY KEY, source, fetched_at, body JSON`) plus a per-source
   cursor in kv (`cursor:<source>` = ISO time of the newest item seen). Dedupe on `id` and on a content hash of
   `brand + normalized text`.
3. Config in `config.py`, read from `.env` (update `.env.example` with comments):
   `SENSING_MODE`, `LIVE_POLL_SECONDS=300`, `LIVE_LOOKBACK_HOURS=72`, `LIVE_MAX_ITEMS_PER_SOURCE=50`, and per-source
   settings listed in Phase 2. Secrets only come from `.env`; never log them.

## Phase 2: adapters (all optional, each enabled only when configured)

Use only the standard library (`urllib`, `imaplib`, `email`, `xml.etree`, `json`) unless stated. Every HTTP call
gets a timeout of 15 s, a descriptive User-Agent, retry with exponential backoff on 429/5xx (max 3 tries), and
respects documented rate limits.

1. **`gmail_imap.py`, seed inbox (most important).** IMAP over SSL to `imap.gmail.com` with an app password
   (`GMAIL_USER`, `GMAIL_APP_PASSWORD`, `GMAIL_LABEL` default `INBOX`). Fetch messages since the cursor, parse
   subject, sender and the plain-text body (fall back to stripped HTML), drop the unsubscribe footer the same way
   `World._messages()` does. Channel `email`. Tier 1 when the sender domain belongs to a competitor
   (configurable map `COMPETITOR_DOMAINS`).
2. **`reddit.py`.** Public JSON endpoints (`https://www.reddit.com/r/<sub>/search.json?q=...&restrict_sr=1&sort=new`)
   with a proper User-Agent; optional OAuth if `REDDIT_CLIENT_ID`/`REDDIT_SECRET` are set. Settings:
   `REDDIT_SUBREDDITS` (default `bangalore,mumbai,delhi,india,IndianFood`) and `REDDIT_QUERIES` built from competitor
   names and offer words ("offer", "free", "2X", "discount", "combo"). Channel `social`, Tier 3.
3. **`youtube.py`.** YouTube Data API v3 `search.list` + `videos.list` with `YOUTUBE_API_KEY`; search the
   competitor names, restricted to `regionCode=IN`, `publishedAfter=cursor`. Use title + description as text, and the
   thumbnail as an image URL. Channel `video`; Tier 1 if the channel ID is in `OFFICIAL_YOUTUBE_CHANNELS`, else Tier 3.
   Track quota use and stop for the day at 80% of `YOUTUBE_DAILY_QUOTA` (default 10000).
4. **`google_news_rss.py`.** `https://news.google.com/rss/search?q=<query>&hl=en-IN&gl=IN&ceid=IN:en` for each
   competitor and for cultural watch queries (`NEWS_QUERIES`, e.g. "Bengaluru weather", "Lohri", "Republic Day
   offers"). Channel `news`, Tier 2.
5. **`apify_instagram.py`.** Apify REST `run-sync-get-dataset-items` for the actor in `APIFY_INSTAGRAM_ACTOR`, with
   `APIFY_TOKEN` and `INSTAGRAM_HANDLES` (the competitors' official handles). Map the caption to text and the image or
   reel cover URLs to `image_urls`. Channel `social`, Tier 1 (official handles only). Cap results with
   `APIFY_MAX_ITEMS` to stay inside the free monthly credits.
6. **`x_api.py`** (disabled by default, pay per use). Recent search with `X_BEARER_TOKEN`, query from competitor
   names; hard stop at `X_MAX_READS_PER_DAY` (default 200).
7. **`mcp_generic.py`, any MCP server.** Use the official `mcp` Python SDK (lazy import; tell the user to
   `pip install mcp` if missing). Read `data/mcp_sources.json`, a list of entries:
   ```json
   {"name": "reddit_mcp", "transport": "stdio", "command": "npx", "args": ["-y", "reddit-buddy-mcp"],
    "tool": "search_posts", "arguments": {"query": "{competitor} offer", "limit": 20},
    "items_path": "posts", "map": {"id": "id", "text": "selftext", "title": "title", "url": "url",
    "author": "author", "published_at": "created_utc"}, "channel": "social", "tier": 3}
   ```
   Also support `"transport": "http"` with a `url` and an optional `headers` entry that names an env var
   (e.g. `"Authorization": "Bearer ${APIFY_TOKEN}"`). Expand `{competitor}` for each competitor. Map tool results to
   `RawItem` with the given field map (support dotted paths). Add a sample `data/mcp_sources.example.json` with
   entries for a Reddit MCP, a YouTube MCP and the Apify MCP (`https://mcp.apify.com`).

## Phase 3: images through the poster reader

- Download each image URL (max 5 MB, JPEG/PNG/WebP only) to `data/live_media/<sha1>.jpg`. Give it the poster ID
  `LIVE-IMG-<sha1[:8]>`.
- Add `PosterReader.read_file(path, poster_id)` to `agents/vision.py` that runs the live provider (Gemini or Bedrock)
  on a file that is not in the cache. When `VISION_PROVIDER=cache`, return `{"read_by": "not read (vision off)"}` and
  keep the image as evidence without facts.
- Store live reads in a `live_poster_reads` kv entry so an image is read only once.

## Phase 4: grouping live items into signals

Live items have no `offer_id`, so add `fingerprint_offer(brand, facts)` in `agents/signals.py`:
- Run `extract_offer()` on every live message and on each image read.
- Group key = `brand` + `mechanic` + `end date` (or the ISO week of `published_at` when there is no end date) +
  the key number (multiplier, price or discount). Items within 3 days and with the same key are one offer.
  Merge near-duplicates when text similarity (token Jaccard) is at least 0.6.
- Signal id `SIG-LIVE-<brand-slug>-<hash6>`; `offer_id` = the group key.
- `evidence_tier` = the best tier in the group. A group with only Tier 3 evidence and fewer than 2 independent
  authors is **quarantined** (status `QUARANTINED`, reason "R08: only unverified user posts"), never decided on.
  This becomes trigger T27 when corroborated later.
- Keep `compare_facts()` conflict detection across sources (T30).
- `SignalBuilder.build(until)` must merge replay and live messages according to `SENSING_MODE`.

## Phase 5: pipeline, API and UI

- `pipeline.py`:
  - In `live` mode `clock()` returns the real current time in IST.
  - `sense()` = poll all enabled adapters, normalize and store new items, rebuild signals, re-decide pending
    recommendations.
  - Add `poll_live() -> dict` returning per-source counts `{fetched, new, filtered_out, errors}`.
- `server.py`:
  - `POST /api/live/poll` and `GET /api/live/status`: per source, enabled, last poll, last error, items today, and
    quota used.
  - An optional background thread that polls every `LIVE_POLL_SECONDS` when `SENSING_MODE` is `live` or `hybrid`.
    It must stop cleanly on Ctrl+C.
- `web/app.js`:
  - A **Sources** tab showing that status, with a "Poll now" button.
  - On signal cards and evidence rows, a `LIVE` badge plus the source name and link.
  - In live mode, the header clock shows the real time and "Next day" becomes "Poll now".
- Everything is logged to the decision log (`sensing`, `live_poll`, with counts, never with tokens).

## Phase 6: tests (no network)

- Add `tests/fixtures/live/` with recorded JSON or XML responses for each adapter (Reddit search JSON, YouTube search
  JSON, a Google News RSS sample, an Apify dataset sample, an MCP tool result, and an `.eml` email).
- Mock `urllib.request.urlopen`, `imaplib.IMAP4_SSL` and the MCP client.
- Test:
  - brand attribution, including Hinglish and Hindi;
  - metro detection;
  - tier assignment;
  - fingerprint grouping and near-duplicate merging;
  - quarantine of Tier 3-only signals;
  - one failing adapter does not stop the others;
  - cursors prevent reprocessing;
  - PII hashing;
  - live signals flow through `TriggerMapper`, `Planner` and `Drafter` without errors.
- Keep all 15 existing tests green: `python3 -m unittest discover tests -v`.

## Constraints

- The core stays standard library only; `mcp`, `boto3` and `anthropic` are optional, lazy imports with a clear error
  message.
- Do not change the decision logic, guardrails, costing or learning. Live data only feeds `SignalBuilder`.
- Public data only. Respect each platform's terms and rate limits. No login scraping, and no bypassing paywalls or
  robots rules.
- Use type hints, small functions, and a module docstring per file explaining what it does and its limits.
- Update `README.md` with a "Live sources" section: how to get each key (Gmail app password, YouTube API key, Apify
  token, optional X), the `.env` settings, the MCP config format, and costs (free tiers, X pay per use).

## Acceptance criteria

1. With no new settings, `python3 run.py demo` and the UI behave exactly as before; `test_replay_snapshot.py` and the
   15 existing tests pass.
1a. With `SENSING_MODE=live`, `LIVE_ENABLED=true` and every source misconfigured (or the network unplugged), the app
   starts, shows the "Live sources unavailable, showing replay data" banner, and the full replay demo still works.
1b. Switching Replay → Live → Replay in the header returns the replay feed to the same state as before the switch.
2. With only `GOOGLE_NEWS` enabled (no keys), `SENSING_MODE=live python3 run.py` shows real current news signals about
   the competitors within one poll, each with a source link and Tier 2 evidence.
3. With `APIFY_TOKEN` and `VISION_PROVIDER=gemini` set, a real competitor Instagram post image is downloaded, read by
   vision, grouped into a signal, and gets a recommendation with guardrail checks.
4. A Reddit-only rumour is quarantined with reason R08.
5. `/api/live/status` shows each source's health; a wrong API key shows an error for that source only.
