"""YouTube Data API v3: search.list (100 units) per query plus videos.list (1 unit) for full descriptions.
Stops at 80% of YOUTUBE_DAILY_QUOTA; quota is counted per Pacific-time day, as Google does."""
from __future__ import annotations

import datetime as dt
import urllib.parse

from ..base import RawItem, SourceAdapter, SourceError, http_json, iso, parse_time
from ..domain import COMPETITOR_ALIASES

API = "https://www.googleapis.com/youtube/v3/"
SEARCH_COST, VIDEOS_COST = 100, 1
PT = dt.timezone(dt.timedelta(hours=-8))


class YouTube(SourceAdapter):
    name, kind = "youtube", "pull"

    def enabled(self):
        return bool(self.cfg.youtube_api_key)

    def _qkey(self):
        return f"quota:youtube:{dt.datetime.now(PT).date().isoformat()}"

    def quota_used(self):
        return self.store.get(self._qkey(), 0) if self.store else None

    def _spend(self, units):
        if not self.store:
            return
        used = self.store.get(self._qkey(), 0)
        if used + units > 0.8 * self.cfg.youtube_daily_quota:
            raise SourceError(f"YouTube quota guard: {used} of {self.cfg.youtube_daily_quota} units used today (stop at 80%)")
        self.store.put(self._qkey(), used + units)

    def _get(self, path, **params):
        params["key"] = self.cfg.youtube_api_key
        return http_json(API + path + "?" + urllib.parse.urlencode(params))

    def searches(self):
        s = [{"channelId": cid, "brand": b} for cid, b in self.cfg.official_youtube_channels.items()]
        s += [{"q": f"{b} offer", "brand": None} for b in COMPETITOR_ALIASES]
        return s

    def fetch(self, since):
        after = (since or dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=self.cfg.lookback_hours))
        found = {}
        for s in self.searches():
            self._spend(SEARCH_COST)
            params = {"part": "snippet", "type": "video", "order": "date", "regionCode": "IN", "maxResults": 10,
                      "publishedAfter": after.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
            params.update({k: v for k, v in s.items() if k in ("q", "channelId")})
            for it in self._get("search", **params).get("items", []):
                vid = (it.get("id") or {}).get("videoId")
                if vid and vid not in found:
                    found[vid] = s["brand"]
            if len(found) >= self.cfg.max_items_per_source:
                break
        out, ids = [], list(found)[: self.cfg.max_items_per_source]
        for i in range(0, len(ids), 50):
            self._spend(VIDEOS_COST)
            for v in self._get("videos", part="snippet", id=",".join(ids[i:i + 50])).get("items", []):
                sn, vid = v.get("snippet") or {}, v.get("id")
                brand = found.get(vid)
                thumbs = sn.get("thumbnails") or {}
                thumb = (thumbs.get("maxres") or thumbs.get("high") or thumbs.get("default") or {}).get("url")
                out.append(RawItem(id=vid, source=self.name, channel="video", url=f"https://www.youtube.com/watch?v={vid}",
                                   author=sn.get("channelTitle"), published_at=iso(parse_time(sn.get("publishedAt"))),
                                   title=sn.get("title"), text=sn.get("description") or "", image_urls=[thumb] if thumb else [],
                                   language=None, raw={"official": brand is not None, "brand_hint": brand}))
        return out
