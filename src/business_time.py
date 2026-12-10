"""Turnaround arithmetic for the approval matrix (1.7 Org_Approvals): business hours, business days, plain hours.

The pack states turnarounds ("Within 4 business hours", "5 working days") but does not define the working day or a
holiday list. Both come from config/runtime.json -> business_hours, which is an assumption for the team to confirm.
Everything here is pure: a start time in, a due time out.
"""
import datetime as dt, json
from decision_core import DATA

DEFAULT = {"start": "09:30", "end": "18:30", "weekdays": [0, 1, 2, 3, 4]}


def config():
    path = DATA / "config/runtime.json"
    cfg = json.loads(path.read_text(encoding="utf-8")).get("business_hours") if path.exists() else None
    return cfg or DEFAULT


def _hm(text):
    h, m = map(int, text.split(":"))
    return dt.time(h, m)


def _next_open(t, cfg):
    """The first working moment at or after t."""
    start, end = _hm(cfg["start"]), _hm(cfg["end"])
    for _ in range(14):
        if t.weekday() in cfg["weekdays"]:
            if t.time() < start:
                return t.replace(hour=start.hour, minute=start.minute, second=0, microsecond=0)
            if t.time() < end:
                return t
        t = (t + dt.timedelta(days=1)).replace(hour=start.hour, minute=start.minute, second=0, microsecond=0)
    raise ValueError("business_hours has no working day")


def add_business_hours(start, hours, cfg=None):
    cfg = cfg or config()
    end, t, left = _hm(cfg["end"]), _next_open(start, cfg), dt.timedelta(hours=hours)
    while True:
        close = t.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
        if t + left <= close:
            return t + left
        left -= close - t
        t = _next_open(close, cfg)


def add_business_days(start, days, cfg=None):
    """The same clock time, `days` working days later (a request at 16:00 Friday for 1 day is due 16:00 Monday)."""
    cfg, t = cfg or config(), start
    while days:
        t += dt.timedelta(days=1)
        days -= t.weekday() in cfg["weekdays"]
    return t


def due(start, turnaround, cfg=None):
    """turnaround: {"value": n, "unit": "business_hours" | "business_days" | "hours" | "days"} or None -> a datetime or None."""
    if not turnaround:
        return None
    n, unit = turnaround["value"], turnaround["unit"]
    if unit == "business_hours":
        return add_business_hours(start, n, cfg)
    if unit == "business_days":
        return add_business_days(start, n, cfg)
    return start + (dt.timedelta(hours=n) if unit == "hours" else dt.timedelta(days=n))
