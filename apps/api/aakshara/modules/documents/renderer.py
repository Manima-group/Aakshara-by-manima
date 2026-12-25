"""Server-side PDF renderer for structured templates (no HTML/JS, no remote assets).

Deterministic output (reportlab invariant mode) so checksums prove historical documents are unchanged.
Fonts: DejaVu Sans when installed (Latin + rupee sign). Telugu/Hindi shaping is NOT performed by
reportlab; multilingual output requires the HarfBuzz-capable renderer tracked as an open item
(docs/contracts/finance-documents.md). Text in those scripts is still stored in snapshots.
"""
from __future__ import annotations

import io
import os
from typing import Any

import qrcode
from reportlab.lib.pagesizes import A4, A5
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from ...core.errors import Unprocessable

RENDERER_VERSION = "rl-2"  # rl-2: wrapped text, no truncation, whole QR/signature blocks
PAGE_SIZES = {"A4": A4, "A5": A5, "80mm": (80 * mm, 200 * mm), "58mm": (58 * mm, 200 * mm)}
BLOCK_TYPES = {"heading", "text", "field", "fields", "table", "qr", "signature", "line", "spacer", "total", "words"}
ALLOWED_KEYS = {"type", "text", "path", "label", "paths", "rows_path", "columns", "size", "align", "height", "caption"}
FIELD_PATHS = {
    "institution.name", "institution.campus", "institution.address", "document.number", "document.date",
    "document.title", "student.name", "student.admission_no", "student.class", "payment.mode", "payment.reference",
    "payment.amount", "payment.amount_words", "balance.remaining", "balance.paid_to_date", "balance.assessed",
    "academic_year", "subject.name", "subject.id_no", "data.purpose", "data.detail", "data.period", "data.remarks",
    "refund.amount", "refund.original_receipt", "verification.url",
}
DEFAULT_FONT = "Helvetica"
_font = None


def _font_name() -> str:
    global _font
    if _font is None:
        _font = DEFAULT_FONT
        # Noto Sans preferred (Indic-ready family); DejaVu fallback; Helvetica (Latin-1 only) as last resort.
        # Limitation: reportlab does not shape complex scripts (Telugu/Hindi conjuncts) - documented in contracts.
        for name, path in (("NotoSans", "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
                           ("DejaVuSans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")):
            if os.path.exists(path):
                pdfmetrics.registerFont(TTFont(name, path))
                _font = name
                break
    return _font


def validate_schema(schema: Any) -> dict:
    if not isinstance(schema, dict) or not isinstance(schema.get("blocks"), list):
        raise Unprocessable("Template schema must contain blocks", code="template_invalid")
    if schema.get("page", "A4") not in PAGE_SIZES:
        raise Unprocessable("Unsupported page size", code="template_invalid")
    if len(schema["blocks"]) > 80:
        raise Unprocessable("Too many blocks", code="template_invalid")
    for b in schema["blocks"]:
        if not isinstance(b, dict) or b.get("type") not in BLOCK_TYPES or set(b) - ALLOWED_KEYS:
            raise Unprocessable("Unsupported template block", code="template_invalid", details={"block": str(b)[:120]})
        for k in ("path",):
            if k in b and b[k] not in FIELD_PATHS:
                raise Unprocessable("Field not allowed in templates", code="template_field_not_allowed", details=b[k])
        for p in b.get("paths", []):
            if p not in FIELD_PATHS:
                raise Unprocessable("Field not allowed in templates", code="template_field_not_allowed", details=p)
        for v in (b.get("text"), b.get("label"), b.get("caption")):
            if isinstance(v, str) and ("<" in v or ">" in v or len(v) > 300):
                raise Unprocessable("Markup is not allowed in templates", code="template_markup")
        if "rows_path" in b and b["rows_path"] not in ("lines",):
            raise Unprocessable("Table source not allowed", code="template_field_not_allowed")
    if "theme" in schema:
        th = schema["theme"]
        if not isinstance(th, dict) or any(not (isinstance(v, str) and len(v) == 7 and v.startswith("#")) for v in th.values()):
            raise Unprocessable("Theme colours must be #RRGGBB", code="template_invalid")
    return schema


def _get(snapshot: dict, path: str) -> str:
    cur: Any = snapshot
    for part in path.split("."):
        cur = cur.get(part) if isinstance(cur, dict) else None
    return "" if cur is None else str(cur)


def money(minor: int | None, currency: str = "INR") -> str:
    if minor is None:
        return ""
    rupees, paise = divmod(int(minor), 100)
    s = str(rupees)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups) + "," + tail
    return f"{'INR' if currency == 'INR' else currency} {s}" + (f".{paise:02d}" if paise else "")


def _hex(c: str):
    from reportlab.lib.colors import HexColor

    return HexColor(c)


def wrap(text: str, font: str, size: float, width: float) -> list[str]:
    """Split text into lines that fit `width` points (by measured glyph width). Nothing is cut off: a word longer
    than the line is broken across lines."""
    out: list[str] = []
    for para in (text or "").split("\n"):
        cur = ""
        for word in para.split(" "):
            cand = f"{cur} {word}" if cur else word
            if pdfmetrics.stringWidth(cand, font, size) <= width:
                cur = cand
                continue
            if cur:
                out.append(cur)
            cur = ""
            while pdfmetrics.stringWidth(word, font, size) > width:  # a single over-long word
                n = len(word)
                while n > 1 and pdfmetrics.stringWidth(word[:n], font, size) > width:
                    n -= 1
                out.append(word[:n])
                word = word[n:]
            cur = word
        out.append(cur)
    return out or [""]


def render(schema: dict, snapshot: dict, *, watermark: str | None = None, trace: list | None = None) -> bytes:
    """`trace`, when given, receives (page, x, y, text, font_size, max_width) for every string drawn (tests use it to
    prove nothing overflows the page or is lost at a page break)."""
    validate_schema(schema)
    size = PAGE_SIZES[schema.get("page", "A4")]
    narrow = size[0] < 100 * mm
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=size, invariant=1, pageCompression=0)
    c.setTitle(_get(snapshot, "document.title") or "Document")
    font = _font_name()
    theme = schema.get("theme", {})
    primary = _hex(theme.get("primary", "#10234B"))
    margin = 6 * mm if narrow else 18 * mm
    width = size[0] - 2 * margin
    y = size[1] - margin
    page = 1
    fs = 10.0

    def setfont(n):
        nonlocal fs
        fs = n
        c.setFont(font, n)

    def put(x, yy, txt, room, right=False):
        if trace is not None:
            trace.append((page, x, yy, txt, fs, room))
        (c.drawRightString if right else c.drawString)(x, yy, txt)

    def newline(h):
        nonlocal y, page
        y -= h
        if y < margin + 20:
            c.showPage()
            page += 1
            c.setFont(font, fs)
            y = size[1] - margin
            if watermark:
                _wm()

    def lines(txt, step, room=None):
        """Draw wrapped text from the current position; each wrapped line advances by `step`."""
        for ln in wrap(txt, font, fs, room or width):
            put(margin, y - fs, ln, room or width)
            newline(step)

    def _wm():
        c.saveState()
        c.setFont(font, 40 if not narrow else 18)
        c.setFillGray(0.85)
        c.translate(size[0] / 2, size[1] / 2)
        c.rotate(35)
        c.drawCentredString(0, 0, watermark)
        c.restoreState()

    if watermark:
        _wm()
    base = 8 if narrow else 10
    for b in schema["blocks"]:
        t = b["type"]
        if t == "heading":
            c.setFillColor(primary)
            setfont(base + 6)
            lines(b.get("text") or _get(snapshot, b.get("path", "")), base + 10)
            c.setFillGray(0)
            newline(2)
        elif t in ("text", "caption"):
            setfont(base)
            lines(b.get("text") or "", base + 5)
            newline(1)
        elif t == "field":
            setfont(base)
            lines(f"{b.get('label', '')}: {_get(snapshot, b['path'])}", base + 5)
        elif t == "fields":
            setfont(base)
            for p in b["paths"]:
                label = p.split(".")[-1].replace("_", " ").title()
                lines(f"{label}: {_get(snapshot, p)}", base + 4)
        elif t == "table":
            setfont(base)
            rows = snapshot.get("lines") or []
            cur = snapshot.get("currency", "INR")
            amount_w = max([pdfmetrics.stringWidth(money(r.get("amount_minor"), cur), font, base) for r in rows] or [0])
            desc_w = width - amount_w - 6 * mm
            c.setStrokeColor(primary)
            c.line(margin, y - 2, margin + width, y - 2)
            newline(4)
            for r in rows:
                parts = wrap(str(r.get("description", "")), font, base, desc_w)
                put(margin + width, y - base, money(r.get("amount_minor"), cur), amount_w, right=True)
                for ln in parts:
                    put(margin, y - base, ln, desc_w)
                    newline(base + 5)
            c.line(margin, y - 2, margin + width, y - 2)
            newline(4)
        elif t == "total":
            setfont(base + 2)
            amt = money(snapshot.get("payment", {}).get("amount_minor") or snapshot.get("total_minor"),
                        snapshot.get("currency", "INR"))
            aw = pdfmetrics.stringWidth(amt, font, base + 2)
            put(margin + width, y - base - 2, amt, aw, right=True)
            for ln in wrap(b.get("label", "Total received"), font, base + 2, width - aw - 6 * mm):
                put(margin, y - base - 2, ln, width - aw - 6 * mm)
                newline(base + 6)
            newline(4)
        elif t == "words":
            setfont(base - 1)
            lines(_get(snapshot, "payment.amount_words"), base + 4)
            newline(2)
        elif t == "qr":
            url = _get(snapshot, "verification.url")
            if url:
                s = 22 * mm if narrow else 28 * mm
                if y - s < margin + 20:
                    newline(y)  # keep the code whole on the next page
                img = qrcode.make(url)
                bio = io.BytesIO()
                img.save(bio, format="PNG")
                bio.seek(0)
                c.drawImage(ImageReader(bio), margin + width - s, y - s, s, s)
                setfont(base - 2)
                put(margin, y - base, b.get("caption", "Scan to verify authenticity"), width - s - 4 * mm)
                newline(s + 4)
        elif t == "signature":
            if y - 34 < margin + 20:
                newline(y)  # never split a signature line from its label
            setfont(base)
            c.line(margin + width - 60 * mm if not narrow else margin, y - 18, margin + width, y - 18)
            put(margin + width, y - 28, b.get("label", "Authorised signatory"), 60 * mm, right=True)
            newline(34)
        elif t == "line":
            c.setStrokeColor(primary)
            c.line(margin, y - 3, margin + width, y - 3)
            newline(8)
        elif t == "spacer":
            newline(int(b.get("height", 10)))
    copy_label = snapshot.get("copy_label")
    if copy_label:
        c.setFont(font, base)
        c.drawRightString(margin + width, size[1] - margin + 4, copy_label)
    c.setFont(font, base - 3)
    c.drawString(margin, margin - 8, "Generated by Aakshara by Manima. Image stamps/signatures are not cryptographic signatures.")
    c.showPage()
    c.save()
    return buf.getvalue()


DEFAULT_RECEIPT_SCHEMA = {
    "page": "A4",
    "theme": {"primary": "#10234B"},
    "blocks": [
        {"type": "heading", "path": "institution.name"},
        {"type": "field", "label": "Campus", "path": "institution.campus"},
        {"type": "heading", "text": "FEE RECEIPT"},
        {"type": "fields", "paths": ["document.number", "document.date", "academic_year"]},
        {"type": "fields", "paths": ["student.name", "student.admission_no", "student.class"]},
        {"type": "table", "rows_path": "lines"},
        {"type": "total", "label": "Total received"},
        {"type": "words"},
        {"type": "fields", "paths": ["payment.mode", "payment.reference"]},
        {"type": "fields", "paths": ["balance.paid_to_date", "balance.remaining"]},
        {"type": "qr", "caption": "Scan to verify this receipt"},
        {"type": "signature", "label": "Authorised signatory"},
    ],
}
DEFAULT_DOCUMENT_SCHEMA = {
    "page": "A4",
    "blocks": [
        {"type": "heading", "path": "institution.name"},
        {"type": "heading", "path": "document.title"},
        {"type": "fields", "paths": ["document.number", "document.date", "subject.name", "subject.id_no"]},
        {"type": "fields", "paths": ["data.purpose", "data.detail", "data.period", "data.remarks"]},
        {"type": "qr", "caption": "Scan to verify"},
        {"type": "signature", "label": "Principal / Authorised signatory"},
    ],
}
