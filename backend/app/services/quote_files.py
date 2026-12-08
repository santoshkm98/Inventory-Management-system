"""Gets the text out of a vendor's quotation file. Plain code; nothing is sent anywhere.

Text and .eml files work as they are. A PDF needs the optional `pypdf` library and selectable
text; a scanned picture of a page is not read. The file itself is not stored: its text is kept
with the quote when the buyer saves it.
"""

from __future__ import annotations

import io
import re
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser

MAX_BYTES = 5 * 1024 * 1024
MAX_PAGES = 20
MAX_TEXT = 8000
KINDS = (".txt", ".eml", ".pdf")
NO_PDF = ("PDF files cannot be read on this computer yet. Paste the text instead, or install "
          "the PDF library (pip install pypdf).")
NO_TEXT = ("No text could be read. A scanned picture is not read; paste the text or type the "
           "quote in.")


class FileProblem(ValueError):
    """The file cannot be used. The message says why."""


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


class _Words(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in ("br", "p", "tr", "div"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _from_html(html: str) -> str:
    parser = _Words()
    parser.feed(html)
    return "".join(parser.parts)


def _pdf_reader():
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    return PdfReader


def _from_pdf(data: bytes) -> str:
    reader_class = _pdf_reader()
    if reader_class is None:
        raise FileProblem(NO_PDF)
    try:
        reader = reader_class(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages[:MAX_PAGES]]
    except Exception:  # a damaged or locked file can fail in many ways
        raise FileProblem("The PDF could not be opened. Paste the text instead.") from None
    return "\n".join(pages)


def _from_email(data: bytes) -> str:
    message = BytesParser(policy=policy.default).parsebytes(data)
    parts = []
    subject = message.get("subject")
    if subject:
        parts.append(f"Subject: {subject}")
    body = message.get_body(preferencelist=("plain", "html"))
    if body is not None:
        content = body.get_content()
        parts.append(_from_html(content) if body.get_content_subtype() == "html" else content)
    for attached in message.iter_attachments():
        name = (attached.get_filename() or "").lower()
        if name.endswith(".pdf") and _pdf_reader() is not None:
            parts.append(_from_pdf(attached.get_payload(decode=True)))
        elif name.endswith(".txt"):
            parts.append(_decode(attached.get_payload(decode=True)))
        elif name:
            parts.append(f"(Attachment not read: {name})")
    return "\n".join(parts)


def extract(filename: str, data: bytes) -> dict:
    name = (filename or "").strip().lower()
    if not name.endswith(KINDS):
        raise FileProblem("Upload a .txt, .eml or .pdf file.")
    if not data:
        raise FileProblem("The file is empty.")
    if len(data) > MAX_BYTES:
        raise FileProblem("The file is larger than 5 MB.")
    if name.endswith(".pdf"):
        text = _from_pdf(data)
    elif name.endswith(".eml"):
        text = _from_email(data)
    else:
        text = _decode(data)
    text = re.sub(r"[ \t]+", " ", text.replace("\r\n", "\n").replace("\x00", ""))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise FileProblem(NO_TEXT)
    return {"filename": filename.strip()[:200], "text": text[:MAX_TEXT],
            "cut": len(text) > MAX_TEXT}


def message(filename: str, data: bytes) -> dict:
    """A file as a vendor message: its text, and for an .eml who sent it and the subject."""
    found = extract(filename, data)
    sender = subject = None
    text = found["text"]
    if (filename or "").strip().lower().endswith(".eml"):
        parsed = BytesParser(policy=policy.default).parsebytes(data)
        sender = str(parsed.get("from") or "") or None
        subject = str(parsed.get("subject") or "") or None
        if text.startswith("Subject: "):
            text = text.partition("\n")[2].strip() or text
    return {"filename": found["filename"], "sender": sender, "subject": subject, "text": text}
