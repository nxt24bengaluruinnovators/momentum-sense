"""Instagram posts of official competitor handles through an Apify actor (run-sync-get-dataset-items).
Paid per run on Apify; keep APIFY_MAX_ITEMS small. Official handles are Tier 1."""
from __future__ import annotations

import urllib.parse

from ..base import RawItem, SourceAdapter, http_json, iso, parse_time

URL = "https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items?{qs}"


class ApifyInstagram(SourceAdapter):
    name, kind = "apify_instagram", "pull"

    def enabled(self):
        return bool(self.cfg.apify_token and self.cfg.instagram_handles)

    def fetch(self, since):
        handles = self.cfg.instagram_handles
        body = {"username": list(handles), "resultsLimit": self.cfg.apify_max_items}
        if since:
            body["onlyPostsNewerThan"] = since.date().isoformat()
        url = URL.format(actor=urllib.parse.quote(self.cfg.apify_instagram_actor, safe="~"),
                         qs=urllib.parse.urlencode({"timeout": self.cfg.apify_timeout}))
        rows = http_json(url, method="POST", data=body, headers={"Authorization": f"Bearer {self.cfg.apify_token}"},
                         timeout=self.cfg.apify_timeout + 10, tries=1)
        out = []
        for r in rows if isinstance(rows, list) else []:
            pub = parse_time(r.get("timestamp"))
            if since and pub and pub <= since:
                continue
            owner = r.get("ownerUsername") or ""
            brand = handles.get(owner) or handles.get(owner.lower())
            imgs = [u for u in [r.get("displayUrl")] + list(r.get("images") or []) if u]
            out.append(RawItem(id=str(r.get("id") or r.get("shortCode")), source=self.name, channel="social",
                               url=r.get("url"), author=owner, published_at=iso(pub), title=None,
                               text=r.get("caption") or "", image_urls=imgs[:4],
                               raw={"official": brand is not None, "brand_hint": brand, "location_hint": r.get("locationName")}))
            if len(out) >= self.cfg.max_items_per_source:
                break
        return out
