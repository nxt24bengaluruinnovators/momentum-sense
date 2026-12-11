"""Live competitor feed, read-only: recent Instagram posts and Google News headlines for the competitor brands.

Shown in the inbox as raw input. Nothing here runs by itself: a person picks one item and presses "Run agent"
(POST /feed/run in inbox_api.py), which turns it into an offer with make_offer() and hands it to the same agent,
tools and rules as a pack offer. A brand's own Instagram account is Tier 1 evidence and a news report Tier 2
(understand_offer.py), so under R08 a single news item is logged and never becomes a play.

  Instagram    Business Discovery (Meta Graph API). Needs IG_ACCESS_TOKEN in .env at the repo root; the token
               stays on the server. IG_USER_ID is optional: it is looked up from the token when not set.
  Google News  the public RSS search feed, no key. News is Tier 2 under R08.

Results are kept for CACHE_SECONDS so a page that polls does not use up the API's rate limit.

  .venv/bin/python src/live_feed.py            # print the feed
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from email.utils import parsedate_to_datetime
import datetime as dt, hashlib, json, os, sys, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
import llm  # noqa: E402,F401  (importing it loads .env)

GRAPH = "https://graph.facebook.com/v21.0"
CACHE_SECONDS = 60
# brand -> (Instagram username or None, Google News query). Zepto Cafe has no Instagram account of its own.
SOURCES = {
    "Starbucks India": ("starbucksindia", '"Starbucks India"'),
    "Third Wave Coffee": ("thirdwavecoffeeindia", '"Third Wave Coffee"'),
    "Chaayos": ("chaayos", "Chaayos"),
    "Chai Sutta Bar": ("chaisuttabarindia", '"Chai Sutta Bar"'),
    "Cafe Coffee Day": ("cafecoffeeday", '"Cafe Coffee Day"'),
    "Zepto Cafe": (None, '"Zepto Cafe"'),
}
_cache = {}
# How a headline may name each brand. Google's search is loose: it also returns articles that mention the brand
# only in passing, or not at all (an event listing held at one of its cafes, say). Those are left out.
BRAND_WORDS = {"Starbucks India": ["starbucks"], "Third Wave Coffee": ["third wave"], "Chaayos": ["chaayos"],
               "Chai Sutta Bar": ["chai sutta"], "Cafe Coffee Day": ["cafe coffee day", "café coffee day", "coffee day", "ccd"],
               "Zepto Cafe": ["zepto"]}
BRAND_CODES = {"Starbucks India": "SB", "Third Wave Coffee": "TW", "Chaayos": "CH", "Chai Sutta Bar": "CS",
               "Cafe Coffee Day": "CC", "Zepto Cafe": "ZC"}


def _get(url, params=None):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "momentum-sense-feed/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def _ig_user_id(token):
    if os.environ.get("IG_USER_ID"):
        return os.environ["IG_USER_ID"]
    pages = json.loads(_get(f"{GRAPH}/me/accounts", {"fields": "instagram_business_account", "access_token": token}))
    for p in pages.get("data", []):
        if p.get("instagram_business_account"):
            os.environ["IG_USER_ID"] = p["instagram_business_account"]["id"]
            return os.environ["IG_USER_ID"]
    raise RuntimeError("the token's Facebook pages have no Instagram professional account linked")


def instagram(limit=5):
    """-> (rows, errors). One Graph API call per brand."""
    token = os.environ.get("IG_ACCESS_TOKEN")
    if not token:
        return [], ["Instagram: IG_ACCESS_TOKEN is not set (add it to .env at the repo root)"]
    rows, errors = [], []
    try:
        me = _ig_user_id(token)
    except (urllib.error.URLError, RuntimeError, ValueError) as e:
        return [], [f"Instagram: {_reason(e)}"]

    def one(username):
        fields = (f"business_discovery.username({username}){{media.limit({int(limit)})"
                  "{id,caption,timestamp,media_type,permalink,like_count,comments_count}}")
        try:
            return json.loads(_get(f"{GRAPH}/{me}", {"fields": fields, "access_token": token}))["business_discovery"]["media"]["data"]
        except (urllib.error.URLError, KeyError, ValueError) as e:
            return f"Instagram @{username}: {_reason(e)}"

    accounts = [(brand, username) for brand, (username, _) in SOURCES.items() if username]
    with ThreadPoolExecutor(len(accounts)) as pool:
        replies = list(pool.map(one, [u for _, u in accounts]))
    for (brand, username), media in zip(accounts, replies):
        if isinstance(media, str):
            errors.append(media)
            continue
        for m in media:
            rows.append({"id": f"IG-{m['id']}", "source": "instagram", "tier": None, "brand": brand, "account": f"@{username}",
                         "at": dt.datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z").isoformat(),
                         "text": m.get("caption") or "", "media_type": m.get("media_type"), "url": m.get("permalink"),
                         "likes": m.get("like_count"), "comments": m.get("comments_count")})
    return rows, errors


def news(limit=5, days=7):
    """-> (rows, errors). One RSS request per brand."""
    rows, errors = [], []

    def one(query):
        try:
            xml = _get("https://news.google.com/rss/search", {"q": f"{query} when:{int(days)}d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
            return ET.fromstring(xml).findall("./channel/item")
        except (urllib.error.URLError, ET.ParseError) as e:
            return _reason(e)

    with ThreadPoolExecutor(len(SOURCES)) as pool:
        replies = list(pool.map(one, [q for _, q in SOURCES.values()]))
    for brand, items in zip(SOURCES, replies):
        if isinstance(items, str):
            errors.append(f"Google News {brand}: {items}")
            continue
        found = []
        for it in items:
            publisher = it.findtext("source") or ""
            title = it.findtext("title") or ""
            if publisher and title.endswith(f" - {publisher}"):
                title = title[: -len(publisher) - 3]
            if not any(w in title.lower() for w in BRAND_WORDS[brand]):
                continue                                                     # not about this competitor
            try:
                at = parsedate_to_datetime(it.findtext("pubDate")).isoformat()
            except (TypeError, ValueError):
                continue
            guid = it.findtext("guid") or it.findtext("link") or title       # Google's own id is several hundred characters
            found.append({"id": "NEWS-" + hashlib.sha1(guid.encode()).hexdigest()[:10], "source": "news", "tier": 2, "brand": brand, "account": publisher,
                          "at": at, "text": title, "media_type": None, "url": it.findtext("link"), "likes": None, "comments": None})
        rows += sorted(found, key=lambda r: r["at"], reverse=True)[:limit]
    return rows, errors


def _reason(e):
    """A short reason for the page. Never includes the request URL, which carries the token."""
    if isinstance(e, urllib.error.HTTPError):
        try:
            return json.loads(e.read())["error"]["message"]
        except (ValueError, KeyError, TypeError):
            return f"HTTP {e.code}"
    if isinstance(e, urllib.error.URLError):
        return f"could not connect ({e.reason})"
    return str(e) if isinstance(e, RuntimeError) else f"unexpected reply ({type(e).__name__})"


def feed(limit=5, fresh=False):
    """Both sources, newest first. Cached for CACHE_SECONDS unless fresh."""
    hit = _cache.get(limit)
    if hit and not fresh and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    ig, ig_errors = instagram(limit)
    nw, nw_errors = news(limit)
    out = {"fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "cache_seconds": CACHE_SECONDS,
           "counts": {"instagram": len(ig), "news": len(nw)}, "errors": ig_errors + nw_errors,
           "rows": sorted(ig + nw, key=lambda r: dt.datetime.fromisoformat(r["at"]), reverse=True)}
    _cache[limit] = (time.time(), out)
    return out


def make_offer(row, taken_ids):
    """One feed row -> (offer, [signal]) in the shapes of signals/offers.json and signals/signals.json.
    metros is empty: a national account or a news report is not tied to a seed account's city, so the audience is
    sized nationally. The post's image or video is not read; only its text is evidence."""
    code = BRAND_CODES.get(row["brand"], "XX")
    n = 1 + sum(1 for i in taken_ids if i.startswith(f"LIVE-{code}-"))
    offer_id = f"LIVE-{code}-{n:02d}"
    signal = {"signal_id": row["id"], "channel": row["source"], "received_at": row["at"], "metros": [], "text": row["text"],
              "account": row["account"], "source_url": row["url"]}
    offer = {"offer_id": offer_id, "brand": row["brand"], "signal_ids": [row["id"]], "channels": [row["source"]], "metros": [],
             "poster_ids": [], "first_seen": row["at"], "last_seen": row["at"], "n_signals": 1, "n_channels": 1, "live": True}
    return offer, [signal]


if __name__ == "__main__":
    f = feed()
    for r in f["rows"]:
        print(f"{r['at'][:16]}  {r['source']:<9} {r['brand']:<18} {r['text'][:90]!r}")
    print(f["counts"], f["errors"])
