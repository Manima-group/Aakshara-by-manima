"""Extract atomic requirement IDs from the master specification PDF (V4-36 evidence format).

Usage: python scripts/traceability/extract_spec.py <spec.pdf|spec.txt> [--out docs/requirements/spec_catalog.csv]

The PDF is 77 pages: 1-3 cover/contents, 4-43 V4-01..V4-40, 44-77 Appendix A (retained V3 pages 1-34).
Each page is split into headed blocks; each block is split into sentences. IDs:
  V4-NN.BB.SS   V4 section NN, block BB, sentence SS
  A-PP.BB.SS    Appendix A original page PP, block BB, sentence SS
Table rows (two or more columns separated by wide gaps) are kept as one atomic row each.
The output is deterministic for a given PDF so IDs stay stable between runs.
"""
from __future__ import annotations

import argparse
import csv
import re
import subprocess
import sys
from pathlib import Path

HEADER_RE = re.compile(r"^\s*(AAKSHARA / V4|MANIMA / AAKSHARA|AAKSHARA \| Master build)")
V4_HEAD_RE = re.compile(r"^\s*V4-(\d{2}) \| (.+?)\s*$")
APPX_SECTION_RE = re.compile(r"^\s*(\d{2}) \| (.+?)\s*$")
TABLE_SPLIT = re.compile(r"\s{3,}")
SENT_SPLIT = re.compile(r"(?<=[.;!?])\s+(?=[A-Z0-9\"(])")
ABBREV = ("e.g.", "i.e.", "etc.", "vs.", "Rs.", "No.")


def load_text(src: Path) -> str:
    if src.suffix.lower() == ".pdf":
        return subprocess.run(["pdftotext", "-layout", str(src), "-"], check=True, capture_output=True, text=True).stdout
    return src.read_text()


def is_heading(line: str, nxt: str | None) -> bool:
    s = line.strip()
    return (bool(s) and len(s) <= 70 and not s.endswith((".", ",", ";", ":")) and not TABLE_SPLIT.search(s)
            and nxt is not None and bool(nxt.strip()) and s[0].isupper())


def sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    parts, buf = [], ""
    for p in SENT_SPLIT.split(text):
        buf = f"{buf} {p}".strip() if buf else p
        if not buf.endswith(ABBREV):
            parts.append(buf)
            buf = ""
    if buf:
        parts.append(buf)
    return parts


def blocks_of(lines: list[str]) -> list[tuple[str, list[str]]]:
    """Group lines into (heading, body_lines) using blank lines; table rows stay separate lines."""
    raw: list[list[str]] = [[]]
    for ln in lines:
        if ln.strip():
            raw[-1].append(ln.rstrip())
        elif raw[-1]:
            raw.append([])
    raw = [b for b in raw if b]
    out: list[tuple[str, list[str]]] = []
    pending_heading = ""
    for b in raw:
        if len(b) == 1 and is_heading(b[0], "x") and not TABLE_SPLIT.search(b[0].strip()):
            pending_heading = (pending_heading + " / " if pending_heading else "") + b[0].strip()
            continue
        if is_heading(b[0], b[1] if len(b) > 1 else None):
            head, body = b[0].strip(), b[1:]
        else:
            head, body = "", b
        out.append(((pending_heading + (" / " if pending_heading and head else "") + head) or "(untitled)", body))
        pending_heading = ""
    return out


def atomic_rows(body: list[str]) -> list[str]:
    """Table-like lines become one row each; prose is joined and split into sentences."""
    rows: list[str] = []
    prose: list[str] = []
    for ln in body:
        cells = [c for c in TABLE_SPLIT.split(ln.strip()) if c]
        if len(cells) >= 2 and not ln.strip().endswith((",",)):
            if prose:
                rows.extend(sentences(" ".join(prose)))
                prose = []
            rows.append(" | ".join(cells))
        else:
            prose.append(ln.strip())
    if prose:
        rows.extend(sentences(" ".join(prose)))
    return [r for r in rows if len(r) > 3]


def extract(text: str) -> list[dict]:
    pages = text.split("\f")
    out: list[dict] = []
    for pno, page in enumerate(pages, start=1):
        lines = [ln for ln in page.splitlines() if not HEADER_RE.match(ln)]
        # drop footer page-number lines
        lines = [ln for ln in lines if not re.fullmatch(r"\s*\S.*\s{6,}\d{1,2}\s*", ln) or V4_HEAD_RE.match(ln)]
        if 4 <= pno <= 43:
            sec = None
            for i, ln in enumerate(lines):
                m = V4_HEAD_RE.match(ln)
                if m:
                    sec = m.group(1)
                    lines[i] = m.group(2)  # first block heading
                    lines = lines[i:]
                    break
            if sec is None:
                continue
            prefix, source = f"V4-{sec}", f"V4-{sec} (PDF p{pno})"
        elif pno >= 44:
            prefix, source = f"A-{pno - 43:02d}", f"Appendix A p{pno - 43} (PDF p{pno})"
            lines = [APPX_SECTION_RE.sub(lambda m: m.group(2), ln) if APPX_SECTION_RE.match(ln) else ln for ln in lines]
        else:
            continue
        for bi, (head, body) in enumerate(blocks_of(lines), start=1):
            for si, txt in enumerate(atomic_rows(body), start=1):
                out.append({"requirement_id": f"{prefix}.{bi:02d}.{si:02d}", "source": source, "page": pno,
                            "heading": head, "text": txt})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path)
    ap.add_argument("--out", type=Path, default=Path("docs/requirements/spec_catalog.csv"))
    a = ap.parse_args()
    rows = extract(load_text(a.src))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["requirement_id", "source", "page", "heading", "text"])
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} atomic requirements -> {a.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
