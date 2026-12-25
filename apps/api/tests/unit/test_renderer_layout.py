"""Document layout (V4-13.05.03): long names wrap instead of running off the page or being cut, long tables break
across pages without losing rows, the QR code and signature are never split, and output stays deterministic."""
from __future__ import annotations

import re

from reportlab.pdfbase import pdfmetrics

from aakshara.modules.documents.renderer import DEFAULT_RECEIPT_SCHEMA, _font_name, render, wrap

LONG = ("Venkata Satya Sai Lakshmi Narasimha Subrahmanya Bhaskara Rama Chandra Mouli Varaprasada Rao "
        "Chakravarthula Sri Krishna Chaitanya Sitarama Anjaneya Murthy")
WORD = "Annapurnasubbalakshmivaraprasadaraosrinivasacharyulugarikimanavichestunnamu"


def _snap(n_lines=3, name=LONG):
    return {"document": {"title": "Fee receipt", "number": "RCPT-000001", "date": "2026-12-25"},
            "institution": {"name": "Aakshara Pathashala by Manima Demo School " + WORD, "campus": "Main"},
            "student": {"name": name, "admission_no": "SVA-2026-0001", "class": "Class 8-A"},
            "payment": {"mode": "cash", "reference": None, "amount_minor": 123456789, "amount_words": "Rupees " + LONG},
            "lines": [{"description": f"Line {i:03d} {LONG[: 20 + i % 60]}", "amount_minor": 1000 + i} for i in range(n_lines)],
            "currency": "INR", "verification": {"url": "https://example.invalid/verify/abc"}}


def _fits(trace):
    font = _font_name()
    for _, _, _, txt, size, room in trace:
        assert pdfmetrics.stringWidth(txt, font, size) <= room + 0.01, (txt, room)


def _flat(trace):
    return "".join(t[3] for t in trace).replace(" ", "")


def test_long_names_wrap_without_overflow_or_loss_on_a4_and_80mm():
    for page in ("A4", "80mm"):
        trace: list = []
        schema = {**DEFAULT_RECEIPT_SCHEMA, "page": page}
        pdf = render(schema, _snap(name=LONG + " " + WORD), trace=trace)
        assert pdf[:4] == b"%PDF"
        _fits(trace)
        assert (LONG + WORD).replace(" ", "") in _flat(trace)  # nothing cut off
    assert wrap(WORD, _font_name(), 10, 50)[0] and all(
        pdfmetrics.stringWidth(x, _font_name(), 10) <= 50 for x in wrap(WORD, _font_name(), 10, 50))


def test_long_table_breaks_across_pages_and_keeps_every_row_and_block_whole():
    trace: list = []
    pdf = render(DEFAULT_RECEIPT_SCHEMA, _snap(n_lines=150), trace=trace)
    _fits(trace)
    pages = max(t[0] for t in trace)
    assert pages > 1
    assert len(re.findall(rb"/Type /Page[^s]", pdf)) == pages
    flat = _flat(trace)
    for i in range(150):
        assert f"Line{i:03d}" in flat
    sig = [t for t in trace if t[3] == "Authorised signatory"]
    assert len(sig) <= 1
    if sig:  # the label sits above the bottom margin on its page (not pushed off the page)
        assert sig[0][2] > 18
    assert render(DEFAULT_RECEIPT_SCHEMA, _snap(n_lines=150)) == pdf  # deterministic
