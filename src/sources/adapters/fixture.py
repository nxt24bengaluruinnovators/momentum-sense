"""Offline demo source: reads RawItems from LIVE_FIXTURE_FILE. Times like "-2h" or "-3d" are relative to now."""
from __future__ import annotations

import datetime as dt
import json
import re

from ..base import RawItem, SourceAdapter, SourceError, iso, parse_time

REL = re.compile(r"^-(\d+)([mhd])$")


def resolve_time(value, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    m = REL.match(str(value or ""))
    if m:
        n, unit = int(m.group(1)), {"m": "minutes", "h": "hours", "d": "days"}[m.group(2)]
        return iso(now - dt.timedelta(**{unit: n}))
    return iso(parse_time(value))


class Fixture(SourceAdapter):
    name, kind = "fixture", "pull"

    def enabled(self):
        return bool(self.cfg.fixture_file)

    def fetch(self, since):
        try:
            data = json.loads(self.cfg.fixture_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise SourceError(f"cannot read fixture file: {type(e).__name__}") from None
        rows = data.get("rows", data) if isinstance(data, dict) else data
        out = []
        for r in rows:
            r = dict(r)
            r["published_at"] = resolve_time(r.get("published_at"))
            r.setdefault("source", self.name)
            item = RawItem.from_dict(r)
            out.append(item)
        return out
