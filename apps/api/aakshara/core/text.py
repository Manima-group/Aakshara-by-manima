"""SEC-05 input sanitisation helpers. Output encoding is done by React/Jinja autoescape at render time."""
from __future__ import annotations

import re

import nh3

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
RICH_TAGS = {"p", "br", "strong", "em", "ul", "ol", "li", "a", "h3", "h4", "blockquote"}
RICH_ATTRS = {"a": {"href", "title"}}


def clean_plain(value: str) -> str:
    """Strip control chars and any markup from plain-text fields."""
    v = _CTRL.sub("", value).strip()
    return nh3.clean(v, tags=set(), attributes={}) if "<" in v else v


def clean_rich(value: str) -> str:
    """Allowlisted rich text (notices, lesson text). No scripts, styles, event handlers or javascript: URLs."""
    return nh3.clean(value, tags=RICH_TAGS, attributes=RICH_ATTRS, url_schemes={"https", "mailto"},
                     link_rel="noopener noreferrer nofollow")


CSV_DANGEROUS = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value) -> str:
    """CSV/formula injection protection for exports."""
    s = "" if value is None else str(value)
    return "'" + s if s.startswith(CSV_DANGEROUS) else s
