"""Gmail (or any IMAP) inbox subscribed to competitor newsletters. Uses an app password over IMAPS, read-only.
Mail from a competitor domain is Tier 1 (official)."""
from __future__ import annotations

import datetime as dt
import email
import email.policy
import html
import imaplib
import re

from ..base import TIMEOUT, RawItem, SourceAdapter, SourceError, iso, parse_time

HOST, PORT = "imap.gmail.com", 993
FOOTER = re.compile(r"(?is)\n[^\n]*(unsubscribe|manage preferences|you are receiving this).*$")
TAG = re.compile(r"<[^>]+>")


def _body(msg):
    part = msg.get_body(preferencelist=("plain", "html")) if hasattr(msg, "get_body") else None
    if part is None:
        return ""
    text = part.get_content()
    if part.get_content_type() == "text/html":
        text = html.unescape(TAG.sub(" ", re.sub(r"(?is)<(script|style).*?</\1>", " ", text)))
    text = FOOTER.sub("", text)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


class GmailIMAP(SourceAdapter):
    name, kind = "gmail_imap", "pull"

    def enabled(self):
        return bool(self.cfg.gmail_user and self.cfg.gmail_app_password)

    def fetch(self, since):
        since = since or dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=self.cfg.lookback_hours)
        try:
            M = imaplib.IMAP4_SSL(HOST, PORT, timeout=TIMEOUT)
        except TypeError:  # Python < 3.9 signature
            M = imaplib.IMAP4_SSL(HOST, PORT)
        except OSError as e:
            raise SourceError(f"IMAP connect failed: {type(e).__name__}") from None
        try:
            try:
                M.login(self.cfg.gmail_user, self.cfg.gmail_app_password)
            except imaplib.IMAP4.error:
                raise SourceError("IMAP login failed (check GMAIL_USER and GMAIL_APP_PASSWORD)") from None
            typ, _ = M.select(f'"{self.cfg.gmail_label}"', readonly=True)
            if typ != "OK":
                raise SourceError(f"IMAP label not found: {self.cfg.gmail_label}")
            typ, data = M.search(None, "SINCE", since.strftime("%d-%b-%Y"))
            if typ != "OK":
                raise SourceError("IMAP search failed")
            nums = (data[0] or b"").split()[-self.cfg.max_items_per_source:]
            out = []
            for n in nums:
                typ, parts = M.fetch(n, "(RFC822)")
                if typ != "OK" or not parts or not isinstance(parts[0], tuple):
                    continue
                msg = email.message_from_bytes(parts[0][1], policy=email.policy.default)
                pub = parse_time(msg.get("Date"))
                if pub and pub <= since:
                    continue
                mid = (msg.get("Message-ID") or f"{self.cfg.gmail_label}:{n.decode()}").strip("<> ")
                frm = str(msg.get("From") or "")
                out.append(RawItem(id=mid, source=self.name, channel="email", url=None, author=frm,
                                   published_at=iso(pub), title=str(msg.get("Subject") or ""), text=_body(msg)))
            return out
        finally:
            try:
                M.logout()
            except Exception:
                pass
