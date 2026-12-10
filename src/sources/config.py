"""Live-sources settings, read from the environment (and .env). Everything is off unless switched on."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .domain import DEFAULT_COMPETITOR_DOMAINS, DEFAULT_WATCH_TOPICS

ROOT = Path(__file__).resolve().parents[2]
MODES = ("replay", "hybrid", "live")


def load_dotenv(path=ROOT / ".env"):
    """Fill os.environ from .env without overriding values already set. No dependency on python-dotenv."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def _b(env, key, default=False):
    v = env.get(key)
    return default if v is None or v == "" else v.strip().lower() in ("1", "true", "yes", "on")


def _i(env, key, default):
    try:
        return int(env.get(key) or default)
    except ValueError:
        return default


def _list(env, key, default=()):
    v = env.get(key)
    if v is None or v.strip() == "":
        return list(default)
    sep = "|" if "|" in v else ","
    return [x.strip() for x in v.split(sep) if x.strip()]


def _map(env, key):
    """'id1=Brand One,id2=Brand Two' -> {id1: Brand One, ...}"""
    out = {}
    for part in _list(env, key):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _path(env, key, default):
    v = env.get(key) or default
    p = Path(v)
    return p if p.is_absolute() else ROOT / p


@dataclass
class LiveConfig:
    sensing_mode: str = "replay"
    live_enabled: bool = False
    poll_seconds: int = 300
    lookback_hours: int = 72
    max_items_per_source: int = 50
    use_model: bool = True
    auto_decide: bool = True
    console_port: int = 8600
    state_dir: Path = ROOT / "data/state/live"
    media_dir: Path = ROOT / "data/live_media"
    watch_topics: list = field(default_factory=lambda: list(DEFAULT_WATCH_TOPICS))
    vision_provider: str = "cache"
    max_images_per_poll: int = 10
    google_news_enabled: bool = False
    news_queries: list = field(default_factory=list)
    reddit_enabled: bool = False
    reddit_client_id: str = ""
    reddit_secret: str = ""
    reddit_subreddits: list = field(default_factory=lambda: ["india", "bangalore", "mumbai", "delhi", "IndianFood"])
    reddit_queries: list = field(default_factory=list)
    youtube_api_key: str = ""
    official_youtube_channels: dict = field(default_factory=dict)
    youtube_daily_quota: int = 10000
    gmail_user: str = ""
    gmail_app_password: str = ""
    gmail_label: str = "INBOX"
    competitor_domains: list = field(default_factory=lambda: list(DEFAULT_COMPETITOR_DOMAINS))
    apify_token: str = ""
    apify_instagram_actor: str = "apify~instagram-post-scraper"
    instagram_handles: dict = field(default_factory=dict)
    apify_max_items: int = 20
    apify_timeout: int = 120
    x_enabled: bool = False
    x_bearer_token: str = ""
    x_max_reads_per_day: int = 200
    x_official_handles: dict = field(default_factory=dict)
    mcp_sources_file: Path = ROOT / "data/mcp_sources.json"
    fixture_file: Path | None = None

    @classmethod
    def from_env(cls, env=None):
        if env is None:
            load_dotenv()
            env = os.environ
        mode = (env.get("SENSING_MODE") or "replay").strip().lower()
        fixture = env.get("LIVE_FIXTURE_FILE")
        return cls(
            sensing_mode=mode if mode in MODES else "replay",
            live_enabled=_b(env, "LIVE_ENABLED"),
            poll_seconds=max(30, _i(env, "LIVE_POLL_SECONDS", 300)),
            lookback_hours=_i(env, "LIVE_LOOKBACK_HOURS", 72),
            max_items_per_source=_i(env, "LIVE_MAX_ITEMS_PER_SOURCE", 50),
            use_model=_b(env, "LIVE_USE_MODEL", True),
            auto_decide=_b(env, "LIVE_AUTO_DECIDE", True),
            console_port=_i(env, "LIVE_CONSOLE_PORT", 8600),
            state_dir=_path(env, "LIVE_STATE_DIR", "data/state/live"),
            media_dir=_path(env, "LIVE_MEDIA_DIR", "data/live_media"),
            watch_topics=_list(env, "WATCH_TOPICS", DEFAULT_WATCH_TOPICS),
            vision_provider=(env.get("VISION_PROVIDER") or "cache").strip().lower(),
            max_images_per_poll=_i(env, "LIVE_MAX_IMAGES_PER_POLL", 10),
            google_news_enabled=_b(env, "GOOGLE_NEWS_ENABLED"),
            news_queries=_list(env, "NEWS_QUERIES"),
            reddit_enabled=_b(env, "REDDIT_ENABLED") or bool(env.get("REDDIT_CLIENT_ID")),
            reddit_client_id=env.get("REDDIT_CLIENT_ID", ""),
            reddit_secret=env.get("REDDIT_SECRET", ""),
            reddit_subreddits=_list(env, "REDDIT_SUBREDDITS", ["india", "bangalore", "mumbai", "delhi", "IndianFood"]),
            reddit_queries=_list(env, "REDDIT_QUERIES"),
            youtube_api_key=env.get("YOUTUBE_API_KEY", ""),
            official_youtube_channels=_map(env, "OFFICIAL_YOUTUBE_CHANNELS"),
            youtube_daily_quota=_i(env, "YOUTUBE_DAILY_QUOTA", 10000),
            gmail_user=env.get("GMAIL_USER", ""),
            gmail_app_password=env.get("GMAIL_APP_PASSWORD", ""),
            gmail_label=env.get("GMAIL_LABEL") or "INBOX",
            competitor_domains=_list(env, "COMPETITOR_DOMAINS", DEFAULT_COMPETITOR_DOMAINS),
            apify_token=env.get("APIFY_TOKEN", ""),
            apify_instagram_actor=env.get("APIFY_INSTAGRAM_ACTOR") or "apify~instagram-post-scraper",
            instagram_handles=_map(env, "INSTAGRAM_HANDLES"),
            apify_max_items=_i(env, "APIFY_MAX_ITEMS", 20),
            apify_timeout=_i(env, "APIFY_TIMEOUT", 120),
            x_enabled=_b(env, "X_ENABLED"),
            x_bearer_token=env.get("X_BEARER_TOKEN", ""),
            x_max_reads_per_day=_i(env, "X_MAX_READS_PER_DAY", 200),
            x_official_handles=_map(env, "X_OFFICIAL_HANDLES"),
            mcp_sources_file=_path(env, "MCP_SOURCES_FILE", "data/mcp_sources.json"),
            fixture_file=_path(env, "LIVE_FIXTURE_FILE", fixture) if fixture else None,
        )

    def secrets(self):
        vals = [self.reddit_secret, self.youtube_api_key, self.gmail_app_password, self.apify_token, self.x_bearer_token]
        vals += [os.environ.get(k, "") for k in ("OPENROUTER_API_KEY",)]
        return [v for v in vals if v]

    @property
    def store_path(self):
        return self.state_dir / "live.sqlite3"

    @property
    def overlay_root(self):
        return self.state_dir / "overlay"
