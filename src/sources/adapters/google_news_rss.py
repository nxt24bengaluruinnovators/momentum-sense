"""Google News RSS search: free, no key. Tier 2 (press). Titles and snippets only; follow the link for the article."""
from __future__ import annotations

import hashlib
import html
import re
import urllib.parse
import xml.etree.ElementTree as ET

from ..base import RawItem, SourceAdapter, SourceError, http_request, iso, parse_time
from ..domain import COMPETITOR_ALIASES

URL = "https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
TAG = re.compile(r"<[^>]+>")


class GoogleNewsRSS(SourceAdapter):
    name, kind = "google_news_rss", "pull"

    def enabled(self):
        return self.cfg.google_news_enabled

    def queries(self):
        return self.cfg.news_queries or [f'"{b}" offer' for b in COMPETITOR_ALIASES]

    def fetch(self, since):
        out = []
        for q in self.queries():
            _, _, body = http_request(URL.format(q=urllib.parse.quote(q + " when:7d")))
            try:
                root = ET.fromstring(body)
            except ET.ParseError:
                raise SourceError("Google News returned invalid RSS") from None
            for it in root.iter("item"):
                link = (it.findtext("link") or "").strip()
                pub = parse_time(it.findtext("pubDate"))
                if since and pub and pub <= since:
                    continue
                guid = (it.findtext("guid") or link).strip()
                desc = html.unescape(TAG.sub(" ", it.findtext("description") or ""))
                src = it.find("source")
                out.append(RawItem(id=hashlib.sha1(guid.encode()).hexdigest()[:16], source=self.name, channel="news",
                                   url=link, author=src.text if src is not None else None, published_at=iso(pub),
                                   title=html.unescape(it.findtext("title") or ""), text=re.sub(r"\s+", " ", desc).strip(),
                                   raw={"query": q}))
                if len(out) >= self.cfg.max_items_per_source:
                    return out
        return out
