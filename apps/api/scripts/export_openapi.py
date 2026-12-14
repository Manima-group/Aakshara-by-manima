"""Write the OpenAPI document to docs/openapi/openapi.json (CI fails if it is stale).

Usage: uv run python scripts/export_openapi.py [--check]
"""
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("AAKSHARA_ENV", "development")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aakshara.main import create_app  # noqa: E402

out = Path(__file__).resolve().parents[3] / "docs" / "openapi" / "openapi.json"
doc = json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"
if "--check" in sys.argv:
    if not out.exists() or out.read_text() != doc:
        sys.exit("docs/openapi/openapi.json is stale: run `uv run python scripts/export_openapi.py`")
    print("openapi up to date")
else:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc)
    print(f"wrote {out} ({len(doc)} bytes)")
