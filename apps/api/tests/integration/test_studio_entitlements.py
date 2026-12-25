"""V4-22.04.05: every Studio has its own entitlement key, switching one off leaves the others working, and Studio
changes are audited with the actor. Synthetic data only."""
from __future__ import annotations

from sqlalchemy import text

from aakshara.registry.features import BY_KEY

from .w4_support import set_features

STUDIOS = {"studio.forms": "/api/v1/studio/forms", "studio.fields": "/api/v1/studio/fields",
           "studio.reports": "/api/v1/reports/catalog", "studio.website": "/api/v1/studio/website/pages",
           "studio.dashboard": "/api/v1/dashboards/mine"}


def test_each_studio_has_its_own_key_and_audit_history(login, owner_db):
    assert {"studio.forms", "studio.fields", "studio.workflow", "studio.automation", "studio.reports", "studio.dashboard",
            "studio.website", "documents.studio"} <= set(BY_KEY)
    studio = login("studio@school-a.example")
    for path in STUDIOS.values():
        assert studio.get(path).status_code == 200, path
    set_features(login, "school-a", {"studio.website": "off"}, reason="Studio independence test")
    try:
        r = studio.get(STUDIOS["studio.website"])
        assert r.status_code == 403 and r.json()["error"]["details"]["feature"] == "studio.website"
        for key, path in STUDIOS.items():
            if key != "studio.website":
                assert studio.get(path).status_code == 200, key  # the other Studios are unaffected
    finally:
        set_features(login, "school-a", {"studio.website": "inherit"}, reason="Studio independence test done")
    page = studio.put("/api/v1/studio/website/pages", json={"path": "/audit-check", "title": "Audit check",
                                                            "blocks": [{"type": "rich_text", "html": "<p>Hello</p>"}]})
    assert page.status_code == 200, page.text
    owner_db.rollback()
    row = owner_db.execute(text("SELECT actor_user_id, actor_label FROM audit_event WHERE action LIKE 'website.%' "
                                "ORDER BY created_at DESC LIMIT 1")).one()
    assert row[0] is not None and row[1] == "studio@school-a.example"
    assert owner_db.execute(text("SELECT count(*) FROM audit_event WHERE action LIKE 'entitlement.changed_by_manima' "
                                 "AND after::text LIKE '%studio.website%'")).scalar() >= 2
