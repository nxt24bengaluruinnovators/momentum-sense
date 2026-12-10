"""LiveStore: one SQLite file for live items, cursors, quotas, events and stable live offer ids."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS live_items (id TEXT PRIMARY KEY, source TEXT, fetched_at TEXT, content_hash TEXT, body TEXT);
CREATE INDEX IF NOT EXISTS live_items_hash ON live_items(content_hash);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, kind TEXT, body TEXT);
"""


def content_hash(brand, text):
    norm = re.sub(r"\s+", " ", re.sub(r"https?://\S+", "", (text or "").lower())).strip()
    return hashlib.sha1(f"{brand or ''}|{norm}".encode()).hexdigest()


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class LiveStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()

    # ---------- items ----------
    def add_item(self, signal, fetched_at=None):
        """Returns 'new', or 'duplicate' when the id or the brand+text hash is already stored."""
        h = content_hash(signal.get("brand"), f"{signal.get('subject') or ''} {signal.get('text') or ''}")
        with self._lock:
            cur = self._db.execute("SELECT 1 FROM live_items WHERE id=? OR content_hash=? LIMIT 1", (signal["signal_id"], h))
            if cur.fetchone():
                return "duplicate"
            self._db.execute("INSERT INTO live_items VALUES (?,?,?,?,?)",
                             (signal["signal_id"], signal.get("source"), fetched_at or _now(), h, json.dumps(signal, ensure_ascii=False)))
            self._db.commit()
            return "new"

    def update_item(self, signal):
        with self._lock:
            self._db.execute("UPDATE live_items SET body=? WHERE id=?", (json.dumps(signal, ensure_ascii=False), signal["signal_id"]))
            self._db.commit()

    def items(self):
        with self._lock:
            rows = self._db.execute("SELECT body FROM live_items ORDER BY fetched_at, id").fetchall()
        return [json.loads(r[0]) for r in rows]

    def count_items(self):
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM live_items").fetchone()[0]

    # ---------- key/value ----------
    def get(self, k, default=None):
        with self._lock:
            r = self._db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else default

    def put(self, k, v):
        with self._lock:
            self._db.execute("INSERT INTO kv VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v, ensure_ascii=False, default=str)))
            self._db.commit()

    def incr(self, k, n=1):
        with self._lock:
            v = int(self.get(k, 0)) + n
            self.put(k, v)
            return v

    def cursor(self, source):
        return self.get(f"cursor:{source}")

    def set_cursor(self, source, value):
        self.put(f"cursor:{source}", value)

    # ---------- events ----------
    def event(self, kind, **body):
        with self._lock:
            self._db.execute("INSERT INTO events (at, kind, body) VALUES (?,?,?)", (_now(), kind, json.dumps(body, ensure_ascii=False, default=str)))
            self._db.commit()

    def events(self, limit=100, kind=None):
        q, args = "SELECT at, kind, body FROM events", []
        if kind:
            q, args = q + " WHERE kind=?", [kind]
        with self._lock:
            rows = self._db.execute(q + " ORDER BY seq DESC LIMIT ?", (*args, limit)).fetchall()
        return [{"at": a, "kind": k, **json.loads(b)} for a, k, b in rows]
