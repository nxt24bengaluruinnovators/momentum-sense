"""Reddit search. Public JSON by default; OAuth client-credentials when REDDIT_CLIENT_ID/REDDIT_SECRET are set.
Tier 3 (user posts). One request per second at most."""
from __future__ import annotations

import base64
import time
import urllib.parse

from ..base import RawItem, SourceAdapter, SourceError, _sleep, http_json, http_request, iso, parse_time
from ..domain import COMPETITOR_ALIASES

GAP = 1.0


class Reddit(SourceAdapter):
    name, kind = "reddit", "pull"

    def __init__(self, cfg, store=None):
        super().__init__(cfg, store)
        self._token, self._last = None, 0.0

    def enabled(self):
        return self.cfg.reddit_enabled

    def _wait(self):
        gap = GAP - (time.monotonic() - self._last)
        if gap > 0:
            _sleep(gap)
        self._last = time.monotonic()

    def _auth(self):
        if not (self.cfg.reddit_client_id and self.cfg.reddit_secret):
            return None
        if self._token:
            return self._token
        basic = base64.b64encode(f"{self.cfg.reddit_client_id}:{self.cfg.reddit_secret}".encode()).decode()
        import json
        _, _, body = http_request("https://www.reddit.com/api/v1/access_token", method="POST",
                                  headers={"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"},
                                  data="grant_type=client_credentials")
        tok = json.loads(body).get("access_token")
        if not tok:
            raise SourceError("Reddit authentication failed")
        self._token = tok
        return tok

    def queries(self):
        return self.cfg.reddit_queries or list(COMPETITOR_ALIASES)

    def fetch(self, since):
        token = self._auth()
        base = "https://oauth.reddit.com" if token else "https://www.reddit.com"
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        subs = "+".join(self.cfg.reddit_subreddits)
        out = []
        for q in self.queries():
            self._wait()
            url = f"{base}/r/{subs}/search.json?" + urllib.parse.urlencode(
                {"q": q, "restrict_sr": 1, "sort": "new", "t": "week", "limit": min(25, self.cfg.max_items_per_source)})
            data = http_json(url, headers=headers)
            for child in (data.get("data") or {}).get("children", []):
                p = child.get("data") or {}
                pub = parse_time(p.get("created_utc"))
                if since and pub and pub <= since:
                    continue
                imgs = [p["url"]] if str(p.get("url", "")).lower().endswith((".jpg", ".jpeg", ".png", ".webp")) else []
                out.append(RawItem(id=p.get("id") or p.get("name"), source=self.name, channel="social",
                                   url="https://www.reddit.com" + p.get("permalink", ""), author=p.get("author"),
                                   published_at=iso(pub), title=p.get("title"), text=p.get("selftext") or "",
                                   image_urls=imgs, raw={"subreddit": p.get("subreddit"), "location_hint": p.get("subreddit")}))
                if len(out) >= self.cfg.max_items_per_source:
                    return out
        return out
