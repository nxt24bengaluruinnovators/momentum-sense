"""X (Twitter) API v2 recent search, with a hard daily read cap (X_MAX_READS_PER_DAY) because reads are billed."""
from __future__ import annotations

import datetime as dt
import urllib.parse

from ..base import RawItem, SourceAdapter, SourceError, http_json, iso, parse_time
from ..domain import COMPETITOR_ALIASES

URL = "https://api.x.com/2/tweets/search/recent?"


class XApi(SourceAdapter):
    name, kind = "x_api", "pull"

    def enabled(self):
        return bool(self.cfg.x_enabled and self.cfg.x_bearer_token)

    def _rkey(self):
        return f"reads:x:{dt.datetime.now(dt.timezone.utc).date().isoformat()}"

    def quota_used(self):
        return self.store.get(self._rkey(), 0) if self.store else None

    def query(self):
        names = " OR ".join(f'"{b}"' for b in COMPETITOR_ALIASES)
        handles = " OR ".join(f"from:{h}" for h in self.cfg.x_official_handles)
        q = f"({names}{' OR ' + handles if handles else ''}) (offer OR off OR free OR points OR deal) -is:retweet"
        return q[:512]

    def fetch(self, since):
        used = self.quota_used() or 0
        left = self.cfg.x_max_reads_per_day - used
        if left < 10:
            raise SourceError(f"X daily read cap reached ({used}/{self.cfg.x_max_reads_per_day})")
        params = {"query": self.query(), "max_results": max(10, min(100, left, self.cfg.max_items_per_source)),
                  "tweet.fields": "created_at,author_id,lang", "expansions": "author_id", "user.fields": "username"}
        if since:
            st = max(since, dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=6, hours=23))
            params["start_time"] = st.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        data = http_json(URL + urllib.parse.urlencode(params), headers={"Authorization": f"Bearer {self.cfg.x_bearer_token}"})
        tweets = data.get("data") or []
        if self.store:
            self.store.put(self._rkey(), used + len(tweets))
        users = {u["id"]: u.get("username") for u in (data.get("includes") or {}).get("users", [])}
        out = []
        for t in tweets:
            user = users.get(t.get("author_id"))
            brand = self.cfg.x_official_handles.get(user or "")
            out.append(RawItem(id=t["id"], source=self.name, channel="social",
                               url=f"https://x.com/{user or 'i'}/status/{t['id']}", author=user,
                               published_at=iso(parse_time(t.get("created_at"))), text=t.get("text") or "",
                               language={"hi": "Hindi"}.get(t.get("lang")),
                               raw={"official": brand is not None, "brand_hint": brand}))
        return out
