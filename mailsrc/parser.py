"""MIME brut → EmailItem."""
from __future__ import annotations

import hashlib
import html
import re
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses, parseaddr, parsedate_to_datetime

from classifier.models import Attachment, EmailItem

_TAGS = re.compile(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", re.IGNORECASE | re.DOTALL)


def _html_to_text(s: str) -> str:
    return " ".join(html.unescape(_TAGS.sub(" ", s)).split())


def _body(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        content = part.get_content()
    except (LookupError, UnicodeError):
        payload = part.get_payload(decode=True) or b""
        content = payload.decode("utf-8", errors="ignore")
    if part.get_content_type() == "text/html":
        content = _html_to_text(content)
    return content[:50000]


def _attachments(msg: EmailMessage) -> list[Attachment]:
    out: list[Attachment] = []
    for part in msg.iter_attachments():
        ctype = part.get_content_type()
        filename = part.get_filename()
        if ctype == "message/rfc822":
            inner = part.get_payload(0) if part.is_multipart() else part.get_content()
            data = inner.as_bytes() if hasattr(inner, "as_bytes") else bytes(inner)
            out.append(Attachment(filename=filename or "message_joint.eml", data=data, content_type=ctype))
            continue
        data = part.get_payload(decode=True)
        if data is None:
            continue
        out.append(Attachment(filename=filename or f"piece_jointe{_ext_for(ctype)}", data=data, content_type=ctype))
    return out


def _ext_for(ctype: str) -> str:
    return {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg"}.get(ctype, ".bin")


def parse_eml(raw: bytes, source_id: str) -> EmailItem:
    msg: EmailMessage = BytesParser(policy=policy.default).parsebytes(raw)  # type: ignore[assignment]
    name, addr = parseaddr(str(msg.get("From", "")))
    date = None
    if msg.get("Date"):
        try:
            date = parsedate_to_datetime(str(msg["Date"]))
        except (TypeError, ValueError):
            date = None
    message_id = str(msg.get("Message-ID", "")).strip() or "sha256:" + hashlib.sha256(raw).hexdigest()
    return EmailItem(
        message_id=message_id,
        source_id=source_id,
        sender=str(msg.get("From", "")),
        sender_email=addr.lower(),
        to=[a.lower() for _, a in getaddresses([str(v) for v in msg.get_all("To", [])]) if a],
        cc=[a.lower() for _, a in getaddresses([str(v) for v in msg.get_all("Cc", [])]) if a],
        subject=" ".join(str(msg.get("Subject", "")).split()),
        body=_body(msg),
        date=date,
        attachments=_attachments(msg),
        raw=raw,
    )
