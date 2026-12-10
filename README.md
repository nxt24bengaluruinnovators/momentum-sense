# Momentum Sense

An agent that reads competitor offers (emails, SMS, WhatsApp, posters, and optionally live social/news sources) and proposes a costed, policy-checked response for Roast Republic, which a human approves in the inbox.

The original pipeline (`src/agent.py`, `src/inbox_api.py`, `web/`) is unchanged. The live-sources feature below is additive and off by default.

## Run locally (no AWS)

```bash
python3.13 -m venv .venv && .venv/bin/pip install requests anthropic pytest
cp .env.example .env                       # add OPENROUTER_API_KEY for model steps (optional)
.venv/bin/python -m pytest -q              # all tests, no network

scripts/run_local.sh --demo                # console at http://127.0.0.1:8600, offline demo source
scripts/run_local.sh                       # same console, sources from .env
```

`run_local.sh` unsets `MS_TABLE`, `MS_BUCKET` and `AGENT_RUNTIME_ARN`, so a local run never writes to the deployed DynamoDB table or calls AgentCore. Use it when the AWS deployment is down or for testing.

The original tools still work as before:

```bash
.venv/bin/python src/agent.py --no-model           # scripted run over data/
.venv/bin/python src/inbox_api.py --serve          # original dev inbox API
```

## Live sources

### Modes

| `SENSING_MODE` | Data the agent sees |
|---|---|
| `replay` (default) | The fixed data in `data/`, exactly as before |
| `hybrid` | `data/` plus live offers |
| `live` | Reference data from `data/` with live offers only |

Hybrid and live never write into `data/`. The console builds a separate copy under `LIVE_STATE_DIR/overlay/<mode>/` (default `data/state/live/`, gitignored). It then runs the unchanged `agent.py` and `inbox_api.py` against that copy through `MS_DATA_DIR`. Each mode has its own state file.

If live mode cannot run, the console falls back to replay and shows "Live sources unavailable, showing replay data". This happens when `LIVE_ENABLED` is false, no source is configured, every source failed on the last poll, or there are no live offers yet.

### Console

`src/live_server.py serve` starts one inbox child per mode and serves `web/live/` with these tabs:

- **Feed**: decisions, with LIVE badges on live offers
- **Sources**: source health
- **Live items**: the signals collected so far
- **Log**: the decision log

It also has approval cards, and buttons for Poll now, Run agent and Replay.

CLI:

```bash
.venv/bin/python src/live_server.py poll [--no-decide]
.venv/bin/python src/live_server.py status
.venv/bin/python src/live_server.py build-overlay
.venv/bin/python src/live_server.py run-agent --mode live [OFFER_ID ...]
```

### Pipeline

1. Each enabled adapter is polled. Its cursor advances only after a successful poll, and one failing source does not stop the others.
2. Each item is normalized into a signal: brand (English, Hinglish and Hindi aliases), metros, language and evidence tier. Personal data is handled as follows:
   - Authors are hashed unless the account is official or the item is a news byline.
   - Emails and phone numbers in the text are masked.
3. Signals are stored in SQLite and deduplicated by source id and by content hash.
4. Images are downloaded with type sniffing and stored as `LIVE-IMG-*` posters. They are read by the vision model only when `VISION_PROVIDER=openrouter`.
5. Signals are grouped into offers using brand, mechanic and the main number, the end date or week, and text similarity.
   - Each group gets a stable `LIVE-<BRAND>-<hash>` id and an `evidence_version`.
   - Conflicting numbers are recorded, not merged silently.
6. **R08 quarantine**: an offer stays QUARANTINED, and is not sent to the agent, while its evidence is only Tier 3 social posts from fewer than 2 distinct authors with no official account.
7. READY offers are written to the overlays, and the agent is run on them when `LIVE_AUTO_DECIDE=true`.
8. **New evidence after a decision**: the cached understanding is cleared and the decision gets a "Live evidence changed (version N)" flag and a log entry. Its status, cost and approval are never changed automatically.

### Sources and keys

| Source | Setting | Cost / limits |
|---|---|---|
| Offline demo | `LIVE_FIXTURE_FILE=data/live_demo/demo_items.json` | Free, no network |
| Google News RSS | `GOOGLE_NEWS_ENABLED=true`, `NEWS_QUERIES` | Free, no key |
| Reddit | `REDDIT_ENABLED=true`; optional `REDDIT_CLIENT_ID`/`REDDIT_SECRET` from reddit.com/prefs/apps | Free, rate-limited |
| YouTube Data API | `YOUTUBE_API_KEY` from Google Cloud console; `OFFICIAL_YOUTUBE_CHANNELS=UCid=Brand` | 10,000 units/day free; search costs 100. Polling stops at 80% of `YOUTUBE_DAILY_QUOTA` |
| Gmail (newsletters) | `GMAIL_USER`, `GMAIL_APP_PASSWORD` (Google account > Security > App passwords), `GMAIL_LABEL` | Free; read-only IMAP |
| Instagram via Apify | `APIFY_TOKEN`, `INSTAGRAM_HANDLES=handle=Brand` | Paid per run on Apify |
| X API | `X_ENABLED=true`, `X_BEARER_TOKEN` | Paid tiers; capped by `X_MAX_READS_PER_DAY` |
| Any MCP server | `MCP_SOURCES_FILE` (copy `data/mcp_sources.example.json` to `data/mcp_sources.json`) | Depends on the server; needs `pip install mcp` |

MCP config rows use the `{meta, rows}` envelope. Each row has:

- `name` and `transport` (`stdio` with `command`/`args`, or `http` with `url`/`headers`)
- `tool` and `arguments`
- optional `per_competitor`, which substitutes `{competitor}` in the arguments
- `items_path` to the list in the result
- `fields`, which maps `id`, `text`, `author`, `published_at`, `url` and `image_urls` to dotted paths

`${ENV}` values are expanded from the environment, so keep tokens in `.env`.

### Known limitations

- **Tier and A00**: the existing decision logic treats evidence as Tier 1 only when every channel is email, SMS or WhatsApp. Live social and news offers therefore usually end as A00 (`needs_review` / `logged`), and a human decides from the evidence shown. Gmail newsletters from a competitor's own domain are Tier 1. The decision rules were not changed for this feature.
- **Unknown metros**: an empty `metros` means unknown. However, `audience.geo_share()` treats unknown as national, so audience estimates for live offers without a city can be too high. Check the evidence before approving.
- Approvals made in **replay** mode in the console write to `data/state/`, the same as the original dev server.
- Platform terms apply. Store only what each platform permits.
