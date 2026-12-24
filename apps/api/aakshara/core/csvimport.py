"""Small CSV import helper shared by staff, marks, fee and university-registration imports (gap build 2026-12-24).

Uploads are pasted or read client-side as text, capped in size and rows. Headers are normalised (case, spaces,
BOM). Every importer validates all rows first and either applies nothing (errors) or everything (clean), so a
half-applied file never happens.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime

from pydantic import BaseModel, Field

from .errors import Unprocessable
from .text import clean_plain

MAX_BYTES = 1_000_000
MAX_ROWS = 2000


class CsvIn(BaseModel):
    csv: str = Field(min_length=3, max_length=MAX_BYTES)
    dry_run: bool = True


def norm(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", h.replace("\ufeff", "").strip().lower()).strip("_")


def read_rows(text: str, required: set[str]) -> list[tuple[int, dict[str, str]]]:
    """Return [(line_no, {header: value})]. Raises 422 for a missing header or an oversized file."""
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    try:
        header = [norm(h) for h in next(reader)]
    except StopIteration as exc:
        raise Unprocessable("The file is empty", code="csv_empty") from exc
    missing = sorted(required - set(header))
    if missing:
        raise Unprocessable("Some required columns are missing", code="csv_missing_columns", details=missing)
    rows = []
    for i, raw in enumerate(reader, start=2):
        if not any(c.strip() for c in raw):
            continue
        rows.append((i, {h: clean_plain(raw[j]) if j < len(raw) else "" for j, h in enumerate(header) if h}))
        if len(rows) > MAX_ROWS:
            raise Unprocessable(f"Too many rows (max {MAX_ROWS})", code="csv_too_many_rows")
    if not rows:
        raise Unprocessable("The file has no data rows", code="csv_empty")
    return rows


def parse_date(v: str) -> date:
    v = v.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    raise ValueError("use YYYY-MM-DD or DD/MM/YYYY")


def parse_rupees(v: str) -> int:
    """'12,500.50' or '₹12500' -> 1250050 minor units. No negatives, at most 2 decimals."""
    s = v.replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
    if not re.fullmatch(r"\d{1,11}(\.\d{1,2})?", s):
        raise ValueError("amount must be a number like 12500 or 12500.50")
    whole, _, frac = s.partition(".")
    return int(whole) * 100 + int((frac + "00")[:2])


def result(rows: int, errors: list[dict], applied: bool, **extra) -> dict:
    return {"rows": rows, "valid": rows - len({e["line"] for e in errors}), "errors": errors[:200],
            "error_count": len(errors), "applied": applied, **extra}
