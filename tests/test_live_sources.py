"""Live sources: no network. Adapters are fed from fixtures or patched transports."""
import datetime as dt
import email
import hashlib
import io
import json
import os
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
FIX = ROOT / "tests/fixtures/live"
DEMO = ROOT / "data/live_demo/demo_items.json"

from sources import base, grouping, media, normalize as nz, overlay, registry  # noqa: E402
from sources.adapters import gmail_imap, google_news_rss, mcp_generic, reddit, youtube, x_api  # noqa: E402
from sources.base import RawItem, SourceAdapter, SourceError  # noqa: E402
from sources.config import LiveConfig  # noqa: E402
from sources.service import LiveService  # noqa: E402
from sources.store import LiveStore  # noqa: E402

UTC = dt.timezone.utc


def cfg(tmp_path, **env):
    base_env = {"LIVE_STATE_DIR": str(tmp_path / "live"), "LIVE_MEDIA_DIR": str(tmp_path / "media"),
                "MCP_SOURCES_FILE": str(tmp_path / "none.json")}
    return LiveConfig.from_env({**base_env, **{k: str(v) for k, v in env.items()}})


def item(text, id="1", channel="social", **kw):
    return RawItem(id=id, source=kw.pop("source", "test"), channel=channel, text=text,
                   published_at=kw.pop("published_at", "2026-12-09T10:00:00+05:30"), **kw)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(base, "_sleep", lambda s: None)
    monkeypatch.setattr(reddit, "_sleep", lambda s: None)


# ---------- config ----------
def test_defaults_are_off_and_replay(tmp_path):
    c = LiveConfig.from_env({})
    assert c.sensing_mode == "replay" and c.live_enabled is False and c.vision_provider == "cache"
    assert LiveConfig.from_env({"SENSING_MODE": "nonsense"}).sensing_mode == "replay"
    c = LiveConfig.from_env({"OFFICIAL_YOUTUBE_CHANNELS": "UC1=Chaayos,UC2=Starbucks India"})
    assert c.official_youtube_channels == {"UC1": "Chaayos", "UC2": "Starbucks India"}


# ---------- normalize ----------
@pytest.mark.parametrize("text,brand,lang", [
    ("Starbucks India has 2X stars this weekend", "Starbucks India", "English"),
    ("CCD pe aaj flat Rs 100 off mil raha hai yaar", "Cafe Coffee Day", "Hinglish"),
    ("स्टारबक्स पर रिवॉर्ड्स सदस्यों के लिए नया ऑफर", "Starbucks India", "Hindi"),
    ("चायोस की नई chai, buy 1 get 1", "Chaayos", "Hinglish"),
    ("Third Wave Coffee new winter menu", "Third Wave Coffee", "English"),
])
def test_brand_and_language(tmp_path, text, brand, lang):
    s = nz.normalize(item(text), cfg(tmp_path))
    assert s["brand"] == brand and s["language"] == lang
    assert s["signal_id"].startswith("SIG-LIVE-") and s["provenance"] == "LIVE:test" and s["offer_id"] is None


def test_brand_needs_word_boundaries(tmp_path):
    assert nz.find_brands("accdemo and chaayoss and starbucksy") == []
    assert nz.find_brands("I like CCD.") == ["Cafe Coffee Day"]


def test_irrelevant_dropped_and_watch_topic_kept(tmp_path):
    c = cfg(tmp_path)
    assert nz.normalize(item("Best biryani in Hyderabad?"), c) is None
    s = nz.normalize(item("Any good coffee offer in Pune?"), c)
    assert s["brand"] is None and s["watch_only"] and s["metros"] == ["Pune"]


def test_metros_from_aliases_and_hints(tmp_path):
    assert nz.find_metros("Offer in Bangalore and Gurgaon", "Bombay") == ["Delhi NCR", "Mumbai", "Bengaluru"]
    s = nz.normalize(item("Chaayos BOGO", raw={"location_hint": "Noida"}), cfg(tmp_path))
    assert s["metros"] == ["Delhi NCR"]
    assert nz.normalize(item("Chaayos BOGO"), cfg(tmp_path))["metros"] == []   # unknown, not national


def test_tiers(tmp_path):
    c = cfg(tmp_path)
    assert nz.normalize(item("Chaayos offer", channel="news"), c)["tier"] == 2
    assert nz.normalize(item("Chaayos offer", author="Chaayos <hi@mail.chaayos.com>", channel="email"), c)["tier"] == 1
    assert nz.normalize(item("Chaayos offer", author="friend@gmail.com", channel="email"), c)["tier"] == 3
    assert nz.normalize(item("Chaayos offer", raw={"official": True}), c)["tier"] == 1
    assert nz.normalize(item("Chaayos offer", raw={"tier": 2}), c)["tier"] == 2
    assert nz.normalize(item("Chaayos offer"), c)["tier"] == 3


def test_pii_is_hashed_and_masked(tmp_path):
    c = cfg(tmp_path)
    s = nz.normalize(item("CCD offer, mail me at me@gmail.com or call 98765 43210; terms at offers@cafecoffeeday.com",
                          author="RealPerson"), c)
    assert s["author_key"] == "user:" + hashlib.sha256(b"realperson").hexdigest()[:10]
    assert "me@gmail.com" not in s["text"] and "[email]" in s["text"] and "[phone]" in s["text"]
    assert "offers@cafecoffeeday.com" in s["text"]
    assert nz.normalize(item("Chaayos offer", author="chaayos", raw={"official": True}), c)["author_key"] == "chaayos"
    assert nz.normalize(item("Chaayos offer", author="Example Times", channel="news"), c)["author_key"] == "Example Times"


# ---------- store ----------
def test_store_dedupes_by_id_and_text(tmp_path):
    st, c = LiveStore(tmp_path / "s.db"), cfg(tmp_path)
    a = nz.normalize(item("Chaayos BOGO till 20 Dec", id="a"), c)
    b = nz.normalize(item("Chaayos  BOGO till 20 dec https://x.co/1", id="b"), c)
    assert st.add_item(a) == "new" and st.add_item(a) == "duplicate" and st.add_item(b) == "duplicate"
    assert st.count_items() == 1


# ---------- grouping ----------
def demo_service(tmp_path, **env):
    c = cfg(tmp_path, LIVE_ENABLED="true", SENSING_MODE="live", LIVE_FIXTURE_FILE=str(DEMO), LIVE_AUTO_DECIDE="false", **env)
    return LiveService(c)


def test_demo_grouping_and_quarantine(tmp_path):
    svc = demo_service(tmp_path)
    out = svc.poll()
    assert out["counts"]["fixture"]["new"] == 7 and out["counts"]["fixture"]["filtered_out"] == 1
    by_brand = {}
    for o in svc.offers():
        by_brand.setdefault(o["brand"], []).append(o)
    assert [o["status"] for o in by_brand["Chaayos"]] == ["READY"] and by_brand["Chaayos"][0]["n_signals"] == 2
    assert [o["n_signals"] for o in by_brand["Starbucks India"]] == [2]          # news + Hindi post, same 3X offer
    assert by_brand["Cafe Coffee Day"][0]["status"] == "READY"                   # two different users
    twc = by_brand["Third Wave Coffee"][0]
    assert twc["status"] == "QUARANTINED" and twc["quarantine_reason"].startswith("R08")
    assert all(o["offer_id"].startswith("LIVE-") for o in svc.offers())


def test_near_duplicate_merge_records_conflict(tmp_path):
    st, c = LiveStore(tmp_path / "s.db"), cfg(tmp_path)
    a = nz.normalize(item("Chaayos kulhad chai weekend special 20% off for app members in Delhi", id="a", author="u1"), c)
    b = nz.normalize(item("Chaayos kulhad chai weekend special 25% off for app members in Delhi", id="b", author="u2"), c)
    offers = grouping.group_signals([a, b], st)
    assert len(offers) == 1 and offers[0]["conflicts"] and "25" in offers[0]["conflicts"][0]


def test_offer_ids_are_stable_and_versions_bump(tmp_path):
    st, c = LiveStore(tmp_path / "s.db"), cfg(tmp_path)
    a = nz.normalize(item("Chaayos buy 1 get 1 till 20 Dec", id="a", raw={"official": True}), c)
    first = grouping.group_signals([a], st)[0]
    assert first["evidence_version"] == 1
    again = grouping.group_signals([a], st)[0]
    assert again["offer_id"] == first["offer_id"] and again["evidence_version"] == 1
    b = nz.normalize(item("Chaayos BOGO on kulhad till 20 Dec", id="b", author="x", published_at="2026-12-09T12:00:00+05:30"), c)
    third = grouping.group_signals([a, b], st)[0]
    assert third["offer_id"] == first["offer_id"] and third["evidence_version"] == 2


def test_extract_offer():
    o = grouping.extract_offer("Earn 3X Stars until Dec 31", dt.date(2026, 12, 9))
    assert o["mechanic"] == "points_multiplier" and o["multiplier"] == 3 and o["end_date"] == "2026-12-31"
    assert grouping.extract_offer("Buy one get one free")["mechanic"] == "bogo"
    assert grouping.extract_offer("Flat Rs 100 off above Rs 399")["price_inr"] == 100


# ---------- registry ----------
class Fake(SourceAdapter):
    def __init__(self, name, items=None, error=None):
        super().__init__(None)
        self.name, self.items, self.error, self.seen_since = name, items or [], error, []

    def enabled(self):
        return True

    def fetch(self, since):
        self.seen_since.append(since)
        if self.error:
            raise self.error
        return [i for i in self.items if base.parse_time(i.published_at) > since]


def test_one_failing_adapter_does_not_stop_others(tmp_path):
    c, st = cfg(tmp_path, YOUTUBE_API_KEY="SECRETKEY123"), LiveStore(tmp_path / "s.db")
    bad = Fake("bad", error=SourceError("boom with SECRETKEY123"))
    good = Fake("good", [item("Chaayos BOGO", id="g", source="good")])
    now = dt.datetime(2026, 12, 9, 12, tzinfo=UTC)
    r = registry.poll_all(c, st, [bad, good], now)
    assert r["bad"]["errors"] == 1 and "SECRETKEY123" not in r["bad"]["last_error"] and r["good"]["new"] == 1
    assert st.cursor("bad") is None and st.cursor("good")
    assert st.get("status:bad")["ok"] is False


def test_cursor_prevents_reprocessing(tmp_path):
    c, st = cfg(tmp_path), LiveStore(tmp_path / "s.db")
    a = Fake("a", [item("Chaayos BOGO", id="1", source="a")])
    now = dt.datetime(2026, 12, 9, 12, tzinfo=UTC)
    registry.poll_all(c, st, [a], now)
    r = registry.poll_all(c, st, [a], now + dt.timedelta(minutes=5))
    assert r["a"]["fetched"] == 0 and a.seen_since[1] > a.seen_since[0]


def test_http_retries_429_with_retry_after(monkeypatch):
    calls, waits = [], []

    class Resp(io.BytesIO):
        status, headers = 200, {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout):
        calls.append(req.full_url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(req.full_url, 429, "slow down", {"Retry-After": "7"}, None)
        return Resp(b'{"ok": true}')
    monkeypatch.setattr(base.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(base, "_sleep", waits.append)
    assert base.http_json("https://x.test/a?key=SECRET") == {"ok": True}
    assert waits == [7] and len(calls) == 2


def test_http_error_message_has_no_query_string(monkeypatch):
    def urlopen(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 403, "no", {}, None)
    monkeypatch.setattr(base.urllib.request, "urlopen", urlopen)
    with pytest.raises(SourceError) as e:
        base.http_request("https://x.test/a?key=SECRET")
    assert "SECRET" not in str(e.value)


# ---------- adapters ----------
def test_google_news_rss(tmp_path, monkeypatch):
    body = (FIX / "google_news.xml").read_bytes()
    monkeypatch.setattr(google_news_rss, "http_request", lambda url, **kw: (200, {}, body))
    c = cfg(tmp_path, GOOGLE_NEWS_ENABLED="true", NEWS_QUERIES="chaayos offer")
    a = google_news_rss.GoogleNewsRSS(c)
    got = a.fetch(dt.datetime(2026, 12, 1, tzinfo=UTC))
    assert a.enabled() and len(got) == 1 and got[0].channel == "news" and got[0].author == "Example Times"
    assert nz.normalize(got[0], c)["brand"] == "Chaayos"


def test_reddit_public_json(tmp_path, monkeypatch):
    data = {"data": {"children": [{"data": {"id": "p1", "permalink": "/r/delhi/comments/p1/", "author": "someone",
                                            "created_utc": 1765270000, "title": "Chaayos BOGO", "selftext": "in Delhi",
                                            "subreddit": "delhi", "url": "https://i.redd.it/x.jpg"}}]}}
    monkeypatch.setattr(reddit, "http_json", lambda url, **kw: data)
    c = cfg(tmp_path, REDDIT_ENABLED="true", REDDIT_QUERIES="Chaayos")
    got = reddit.Reddit(c).fetch(None)
    assert got[0].url == "https://www.reddit.com/r/delhi/comments/p1/" and got[0].image_urls == ["https://i.redd.it/x.jpg"]


def test_youtube_quota_guard(tmp_path, monkeypatch):
    st = LiveStore(tmp_path / "s.db")
    c = cfg(tmp_path, YOUTUBE_API_KEY="k", YOUTUBE_DAILY_QUOTA="250", OFFICIAL_YOUTUBE_CHANNELS="UC1=Chaayos")
    def fake(url, **kw):
        if "/search?" in url:
            return {"items": [{"id": {"videoId": "v1"}}]}
        return {"items": [{"id": "v1", "snippet": {"title": "Chaayos BOGO", "description": "till 20 Dec", "channelTitle": "Chaayos",
                                                   "publishedAt": "2026-12-09T05:00:00Z", "thumbnails": {"high": {"url": "https://i.ytimg.com/v1.jpg"}}}}]}
    monkeypatch.setattr(youtube, "http_json", fake)
    yt = youtube.YouTube(c, st)
    with pytest.raises(SourceError, match="quota guard"):
        yt.fetch(None)          # 80% of 250 = 200: two searches fit, the third does not
    assert yt.quota_used() == 200


def test_x_read_cap(tmp_path):
    st = LiveStore(tmp_path / "s.db")
    c = cfg(tmp_path, X_ENABLED="true", X_BEARER_TOKEN="t", X_MAX_READS_PER_DAY="5")
    with pytest.raises(SourceError, match="read cap"):
        x_api.XApi(c, st).fetch(None)


def test_gmail_imap_mock(tmp_path, monkeypatch):
    raw = (FIX / "newsletter.eml").read_bytes()

    class FakeIMAP:
        def __init__(self, host, port, timeout=None):
            self.logged_out = False

        def login(self, u, p):
            assert p == "app-pass"

        def select(self, label, readonly=False):
            assert readonly
            return "OK", [b"1"]

        def search(self, charset, *crit):
            assert crit[0] == "SINCE"
            return "OK", [b"1"]

        def fetch(self, n, what):
            return "OK", [(b"1 (RFC822 {n})", raw)]

        def logout(self):
            pass
    monkeypatch.setattr(gmail_imap.imaplib, "IMAP4_SSL", FakeIMAP)
    c = cfg(tmp_path, GMAIL_USER="w@example.com", GMAIL_APP_PASSWORD="app-pass")
    got = gmail_imap.GmailIMAP(c).fetch(dt.datetime(2026, 12, 1, tzinfo=UTC))
    assert len(got) == 1 and "Unsubscribe" not in got[0].text and got[0].title == "Double Stars this weekend"
    s = nz.normalize(got[0], c)
    assert s["brand"] == "Starbucks India" and s["tier"] == 1 and s["metros"] == ["Mumbai", "Pune"]


def test_mcp_generic_mock(tmp_path, monkeypatch):
    cfgfile = tmp_path / "mcp.json"
    cfgfile.write_text(json.dumps({"meta": {}, "rows": [{
        "name": "social", "transport": "http", "url": "https://mcp.test/mcp", "headers": {"Authorization": "Bearer ${MCP_TEST_TOKEN}"},
        "tool": "search", "arguments": {"q": "{competitor} offer"}, "per_competitor": True, "items_path": "data.posts",
        "fields": {"id": "pid", "text": "body", "author": "user.name", "published_at": "ts", "url": "link"}}]}))
    monkeypatch.setenv("MCP_TEST_TOKEN", "tok")
    calls = []

    def fake(entry, tool, args):
        calls.append((tool, args, mcp_generic.expand_env(entry["headers"])))
        if args["q"].startswith("Chaayos"):
            return {"data": {"posts": [{"pid": "m1", "body": "Chaayos BOGO in Pune", "user": {"name": "u"},
                                        "ts": "2026-12-09T10:00:00Z", "link": "https://s.test/m1"}]}}
        return {"data": {"posts": []}}
    monkeypatch.setattr(mcp_generic, "_call_tool", fake)
    c = cfg(tmp_path, LIVE_ENABLED="true", MCP_SOURCES_FILE=str(cfgfile))
    st = LiveStore(tmp_path / "s.db")
    adapters = [a for a in registry.build_adapters(c, st) if a.kind == "mcp"]
    assert [a.name for a in adapters] == ["mcp:social"]
    r = registry.poll_all(c, st, adapters, dt.datetime(2026, 12, 9, 12, tzinfo=UTC))
    assert r["mcp:social"]["new"] == 1 and len(calls) == 7 and calls[0][2]["Authorization"] == "Bearer tok"
    assert st.items()[0]["provenance"] == "LIVE:mcp:social"


def test_example_mcp_config_parses():
    rows = mcp_generic.load_entries(ROOT / "data/mcp_sources.example.json")
    assert rows and all(not r["enabled"] for r in rows)


# ---------- media ----------
def test_media_sniff_and_cache_mode(tmp_path, monkeypatch):
    jpg = b"\xff\xd8\xff\xe0" + b"0" * 100
    assert media.sniff(jpg) == "jpg" and media.sniff(b"<html>") is None
    monkeypatch.setattr(media, "http_request", lambda url, **kw: (200, {}, jpg))
    c, st = cfg(tmp_path), LiveStore(tmp_path / "s.db")
    s = nz.normalize(item("Chaayos BOGO", image_urls=["https://img.test/a.jpg"]), c)
    st.add_item(s)
    assert media.process_images(c, st) == 1
    pid = st.items()[0]["related_poster_id"]
    assert pid.startswith("LIVE-IMG-") and media.posters(st)[pid]["extracted"] is None
    monkeypatch.setattr(media, "http_request", lambda url, **kw: (200, {}, b"<html>"))
    with pytest.raises(SourceError):
        media.download("https://img.test/b", tmp_path)


# ---------- fallback ----------
def test_fallback_reasons(tmp_path):
    assert LiveService(cfg(tmp_path)).effective_mode("live") == ("replay", "LIVE_ENABLED is false")
    assert LiveService(cfg(tmp_path)).effective_mode("replay") == ("replay", None)
    svc = LiveService(cfg(tmp_path, LIVE_ENABLED="true"))
    assert svc.effective_mode("hybrid")[1] == "no live source is configured"
    svc = demo_service(tmp_path)
    assert svc.effective_mode("live")[1] == "no live offers yet"
    svc.poll()
    assert svc.effective_mode("live") == ("live", None)
    assert any(e["kind"] == "live_fallback" for e in svc.store.events())
    svc.store.put("last_poll", {"counts": {"fixture": {"enabled": True, "errors": 1}}})
    assert svc.effective_mode("live")[1] == "every live source failed on the last poll"


# ---------- overlay and end to end ----------
def _hash_tree(p):
    h = hashlib.sha1()
    for f in sorted(p.rglob("*")):
        if f.is_file() and "state" not in f.relative_to(p).parts and "eval" not in f.relative_to(p).parts:
            h.update(str(f.relative_to(p)).encode()); h.update(f.read_bytes())
    return h.hexdigest()


def test_overlay_never_touches_replay_data_and_decides_end_to_end(tmp_path):
    before = _hash_tree(ROOT / "data")
    svc = demo_service(tmp_path, LIVE_USE_MODEL="false")
    svc.poll()
    ready = sorted(o["offer_id"] for o in svc.offers() if o["status"] == "READY")
    live_offers = json.loads((svc.overlay_dir("live") / "signals/offers.json").read_text())["rows"]
    hybrid_offers = json.loads((svc.overlay_dir("hybrid") / "signals/offers.json").read_text())["rows"]
    replay_offers = json.loads((ROOT / "data/signals/offers.json").read_text())["rows"]
    assert sorted(o["offer_id"] for o in live_offers) == ready
    assert len(hybrid_offers) == len(replay_offers) + len(ready)
    res = svc.decide("live")
    assert res["returncode"] == 0, res["output"]
    sys_state = json.loads((svc.overlay_dir("live") / "state/state.json").read_text())
    assert set(sys_state["decisions"]) == set(ready)
    assert all(d["status"] in ("logged", "needs_review", "pending_approval") for d in sys_state["decisions"].values())
    assert _hash_tree(ROOT / "data") == before


def test_new_evidence_flags_decision_without_changing_it(tmp_path):
    svc = demo_service(tmp_path, LIVE_USE_MODEL="false")
    svc.poll()
    oid = next(o["offer_id"] for o in svc.offers() if o["brand"] == "Chaayos")
    st_path = svc.overlay_dir("live") / "state"
    sys.path.insert(0, str(ROOT / "src"))
    from state import State
    State(st_path).save_decision({"offer_id": oid, "status": "approved", "flags": [], "cost_inr": 1000})
    extra = nz.normalize(item("Chaayos buy 1 get 1 kulhad chai till 20 Dec, Noida too", id="new", author="third",
                              published_at=dt.datetime.now(UTC).isoformat()), svc.cfg)
    svc.store.add_item(extra)
    svc.build_overlays(svc.regroup())
    d = State(st_path).decision(oid)
    assert d["status"] == "approved" and d["cost_inr"] == 1000
    assert any(f.startswith("Live evidence changed") for f in d["flags"]) and d["evidence_changed"]["version"] == 2
    assert any(e["event"] == "live_evidence_changed" for e in State(st_path).read_log())
