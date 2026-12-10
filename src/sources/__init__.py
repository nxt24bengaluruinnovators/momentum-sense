"""Live sources: an opt-in feature that adds live competitor signals next to the replay data.

Nothing in the existing pipeline imports this package. Hybrid and live modes build an *overlay* copy of
data/ (under LIVE_STATE_DIR) and run the unchanged agent and inbox against it through MS_DATA_DIR, so the
replay data, decisions and tests are never touched.

  base       RawItem, SourceAdapter, HTTP helpers (timeouts, retries, Retry-After), redaction
  config     LiveConfig.from_env(): SENSING_MODE, LIVE_ENABLED and per-source settings
  domain     competitor and metro aliases, watch topics, offer words
  normalize  RawItem -> signal row (brand, metros, language, tier, PII hashing)
  store      LiveStore: SQLite items, cursors, quotas, events, stable offer ids
  adapters/  one module per source (Google News RSS, Reddit, YouTube, Gmail IMAP, Apify Instagram, X, MCP, fixture)
  registry   build adapters and poll each in isolation
  media      download images and read them as LIVE-IMG-* posters
  grouping   live signals -> offers (fingerprint, near-duplicate merge, R08 quarantine, conflicts)
  overlay    write the overlay data folder for hybrid or live mode
  service    poll, regroup, build the overlay, auto-decide, effective mode with fallback to replay
"""
