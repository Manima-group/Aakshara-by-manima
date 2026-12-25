"""Form Studio schema and server-side submission validation (V4-20)."""
from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime

from ...core.errors import Unprocessable
from ...core.text import clean_plain
from . import expr

FIELD_TYPES = {"text", "textarea", "numeric", "date", "dropdown", "multiselect", "checkbox", "consent", "address",
               "lookup", "file", "email", "phone", "repeatable_group"}
LOOKUPS = {"grade", "program", "department", "campus"}  # approved lookups only; no unrestricted object lookup
MAX_FIELDS = 80
KEY = re.compile(r"^[a-z][a-z0-9_]{0,59}$")
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")
PHONE = re.compile(r"^\+?[0-9 ]{7,20}$")


def _err(errors, key, issue, message):
    errors.append({"field": key, "issue": issue, "message": message})


def validate_schema(schema: dict) -> dict:
    if not isinstance(schema, dict) or not isinstance(schema.get("fields"), list):
        raise Unprocessable("Schema must contain a fields list", code="schema_invalid")
    fields = schema["fields"]
    if schema.get("closes_at") is not None:  # optional closing time for the version (V4-20.01.05)
        try:
            closes = datetime.fromisoformat(str(schema["closes_at"]))
        except ValueError:
            raise Unprocessable("closes_at must be an ISO date-time", code="schema_invalid") from None
        if closes.tzinfo is None:
            raise Unprocessable("closes_at needs a time zone", code="schema_invalid")
        schema["closes_at"] = closes.isoformat()
    if not fields or len(fields) > MAX_FIELDS:
        raise Unprocessable("Form needs 1-80 fields", code="schema_invalid")
    keys: set[str] = set()
    errors: list = []
    for f in fields:
        k = f.get("key", "")
        if not KEY.match(str(k)) or k in keys:
            _err(errors, k, "key_invalid", "Field key must be unique snake_case")
            continue
        keys.add(k)
        if f.get("type") not in FIELD_TYPES:
            _err(errors, k, "type_invalid", "Unsupported field type")
        label = f.get("label")
        if not isinstance(label, dict) or not label.get("en"):
            _err(errors, k, "label_invalid", "English label required; other languages optional")
        else:
            f["label"] = {lang: clean_plain(str(v))[:200] for lang, v in label.items() if lang in ("en", "te", "hi")}
        if f.get("type") in ("dropdown", "multiselect") and not f.get("options"):
            _err(errors, k, "options_required", "Options required")
        if f.get("type") == "lookup" and f.get("lookup") not in LOOKUPS:
            _err(errors, k, "lookup_not_allowed", "Lookup source is not approved")
        pat = (f.get("validation") or {}).get("pattern")
        if pat is not None:
            if len(pat) > 120:
                _err(errors, k, "pattern_invalid", "Pattern too long")
            else:
                try:
                    re.compile(pat)
                except re.error:
                    _err(errors, k, "pattern_invalid", "Invalid pattern")
        if f.get("audience", "all") not in ("all", "staff"):
            _err(errors, k, "audience_invalid", "audience must be all|staff")
    for f in fields:
        vis = f.get("visible_if")
        if vis:
            try:
                unknown = expr.variables(vis) - keys - {"true", "false", "True", "False"}
                if unknown:
                    _err(errors, f.get("key"), "visible_if_unknown_field", f"Unknown fields: {sorted(unknown)}")
            except expr.ExprError as exc:
                _err(errors, f.get("key"), "visible_if_invalid", str(exc))
    if errors:
        raise Unprocessable("Form schema is invalid", code="schema_invalid", details=errors)
    return schema


def coerce(ftype: str, value, spec: dict, key: str, errors: list):
    v = spec.get("validation") or {}
    if ftype in ("text", "textarea", "address"):
        if not isinstance(value, str):
            return _err(errors, key, "type", "Text expected")
        s = clean_plain(value)
        if len(s) > int(v.get("max_length", 2000 if ftype != "text" else 300)):
            return _err(errors, key, "max_length", "Too long")
        if v.get("pattern") and not re.fullmatch(v["pattern"], s):
            return _err(errors, key, "pattern", "Invalid format")
        return s
    if ftype == "email":
        if not isinstance(value, str) or not EMAIL.match(value):
            return _err(errors, key, "email", "Invalid email")
        return value.lower()
    if ftype == "phone":
        if not isinstance(value, str) or not PHONE.match(value):
            return _err(errors, key, "phone", "Invalid phone")
        return value
    if ftype == "numeric":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return _err(errors, key, "type", "Number expected")
        if "min" in v and value < v["min"] or "max" in v and value > v["max"]:
            return _err(errors, key, "range", "Out of range")
        return value
    if ftype == "date":
        try:
            d = date.fromisoformat(str(value))
        except ValueError:
            return _err(errors, key, "date", "Date expected (YYYY-MM-DD)")
        return d.isoformat()
    if ftype in ("checkbox", "consent"):
        if not isinstance(value, bool):
            return _err(errors, key, "type", "true/false expected")
        return value
    if ftype in ("dropdown", "lookup"):
        allowed = [o["value"] if isinstance(o, dict) else o for o in spec.get("options", [])]
        if ftype == "lookup":
            return clean_plain(str(value))[:60]
        if value not in allowed:
            return _err(errors, key, "option", "Not an allowed option")
        return value
    if ftype == "multiselect":
        allowed = [o["value"] if isinstance(o, dict) else o for o in spec.get("options", [])]
        if not isinstance(value, list) or any(x not in allowed for x in value):
            return _err(errors, key, "option", "Not allowed options")
        return value
    if ftype == "file":
        try:
            return str(uuid.UUID(str(value)))
        except ValueError:
            return _err(errors, key, "file", "File reference expected")
    if ftype == "repeatable_group":
        if not isinstance(value, list) or len(value) > 20:
            return _err(errors, key, "group", "List of up to 20 entries expected")
        out = []
        for i, item in enumerate(value):
            if not isinstance(item, dict):
                _err(errors, f"{key}[{i}]", "group", "Object expected")
                continue
            sub = {}
            for sf in spec.get("fields", []):
                if sf["key"] in item:
                    sub[sf["key"]] = coerce(sf["type"], item[sf["key"]], sf, f"{key}[{i}].{sf['key']}", errors)
            extra = set(item) - {sf["key"] for sf in spec.get("fields", [])}
            if extra:
                _err(errors, f"{key}[{i}]", "field_not_allowed", "Unexpected fields")
            out.append(sub)
        return out
    return _err(errors, key, "type", "Unsupported type")


def file_fields(schema: dict) -> list[str]:
    return [f["key"] for f in schema.get("fields", []) if f.get("type") == "file"]


def closed(schema: dict, now: datetime | None = None) -> bool:
    c = schema.get("closes_at")
    return bool(c) and (now or datetime.now(UTC)) >= datetime.fromisoformat(c)


def validate_submission(schema: dict, data: dict, *, is_staff: bool) -> dict:
    if not isinstance(data, dict) or len(data) > MAX_FIELDS:
        raise Unprocessable("Invalid submission", code="validation_failed")
    fields = {f["key"]: f for f in schema["fields"]}
    errors: list = []
    for k in data:
        if k not in fields:
            _err(errors, k, "field_not_allowed", "Field is not part of this form")
        elif fields[k].get("audience") == "staff" and not is_staff:
            _err(errors, k, "field_not_permitted", "Field cannot be set by this submitter")
    ctx = {k: v for k, v in data.items() if k in fields and isinstance(v, (str, int, float, bool, type(None)))}
    out: dict = {}
    for k, f in fields.items():
        if f.get("audience") == "staff" and not is_staff:
            continue
        visible = True
        if f.get("visible_if"):
            try:
                visible = expr.evaluate(f["visible_if"], ctx)
            except expr.ExprError:
                visible = False
        if not visible:
            if k in data and data[k] not in (None, "", []):
                _err(errors, k, "hidden_field_submitted", "Field is not applicable")
            continue
        val = data.get(k)
        if val is None or val == "" or val == []:
            if f.get("required") or (f.get("type") == "consent" and f.get("required", True)):
                _err(errors, k, "required", "This field is required")
            continue
        if f["type"] == "consent" and val is not True and f.get("required", True):
            _err(errors, k, "required", "Consent is required")
        out[k] = coerce(f["type"], val, f, k, errors)
    if errors:
        raise Unprocessable("Submission validation failed", code="validation_failed", details=errors)
    return out
