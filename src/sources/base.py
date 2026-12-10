"""Shared pieces for source adapters: the RawItem record, the adapter base class and careful HTTP."""
from __future__ import annotations

import datetime as dt
import email.utils
import json
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field

USER_AGENT = "MomentumSense/0.1 (competitor-offer monitor; contact: marketing-ops)"
TIMEOUT = 15
RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_TRIES = 3
MAX_BYTES = 5_000_000


def _sleep(seconds):  # patched in tests
    time.sleep(seconds)


class SourceError(RuntimeError):
    """A source failed (auth, quota, network, bad response). The message must never contain secrets."""


@dataclass
class RawItem:
    id: str
    source: str
    channel: str                      # email, news, social, video
    url: str | None = None
    author: str | None = None
    published_at: str | None = None   # ISO 8601 with offset
    title: str | None = None
    text: str = ""
    image_urls: list = field(default_factory=list)
    language: str | None = None
    raw: dict = field(default_factory=dict)   # official, brand_hint, location_hint, tier, ...

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        keys = cls.__dataclass_fields__.keys()
        return cls(**{k: d[k] for k in keys if k in d})


class SourceAdapter:
    """One source. fetch(since) returns RawItems newer than `since` (an aware datetime or None)."""
    name = "base"
    kind = "pull"

    def __init__(self, cfg, store=None):
        self.cfg, self.store = cfg, store

    def enabled(self) -> bool:
        return False

    def fetch(self, since):
        raise NotImplementedError

    def quota_used(self):
        return None


def redact(text, secrets):
    text = str(text)
    for s in secrets or ():
        if s and len(s) >= 4:
            text = text.replace(s, "***")
    return text


def http_request(url, method="GET", headers=None, data=None, timeout=TIMEOUT, max_bytes=MAX_BYTES, tries=MAX_TRIES):
    """Returns (status, headers, body bytes). Retries 429/5xx with exponential backoff and Retry-After."""
    h = {"User-Agent": USER_AGENT, **(headers or {})}
    if isinstance(data, (dict, list)):
        data = json.dumps(data).encode()
        h.setdefault("Content-Type", "application/json")
    elif isinstance(data, str):
        data = data.encode()
    last = None
    for attempt in range(tries):
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read(max_bytes + 1)
                if len(body) > max_bytes:
                    raise SourceError(f"response larger than {max_bytes} bytes")
                return r.status, dict(r.headers), body
        except urllib.error.HTTPError as e:
            last = e
            if e.code not in RETRY_STATUS or attempt == tries - 1:
                raise SourceError(f"HTTP {e.code} from {url.split('?')[0]}") from None
            wait = 2 ** attempt
            ra = e.headers.get("Retry-After") if e.headers else None
            if ra and ra.isdigit():
                wait = min(int(ra), 60)
            _sleep(wait)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
            if attempt == tries - 1:
                raise SourceError(f"network error for {url.split('?')[0]}: {type(e).__name__}") from None
            _sleep(2 ** attempt)
    raise SourceError(f"request failed: {type(last).__name__}")


def http_json(url, **kw):
    _, _, body = http_request(url, **kw)
    try:
        return json.loads(body)
    except ValueError:
        raise SourceError(f"response from {url.split('?')[0]} is not JSON") from None


IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def parse_time(value):
    """ISO 8601, RFC 2822 or epoch seconds -> aware datetime (UTC assumed when no offset). None if unparseable."""
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
    if isinstance(value, (int, float)):
        return dt.datetime.fromtimestamp(value, dt.timezone.utc)
    s = str(value).strip()
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        pass
    try:
        d = email.utils.parsedate_to_datetime(s)
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        pass
    if s.replace(".", "", 1).isdigit():
        return dt.datetime.fromtimestamp(float(s), dt.timezone.utc)
    return None


def iso(d):
    return d.astimezone(IST).isoformat(timespec="seconds") if d else None
