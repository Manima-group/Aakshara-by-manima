"""Synthetic Studio content: leave workflows (School A one level; School B adds principal when days > 3),
a sample saved report, and published websites for School A and College C."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..entitlements.models import TenantFeatureOverride
from ..tenancy.models import Tenant
from .models import (
    ReportDefinition,
    ReportVersion,
    SitePage,
    SiteVersion,
    WorkflowDefinition,
    WorkflowVersion,
)

_ACT = {"id": "mark", "type": "service_action", "action": "leave.mark_approved"}
_END_OK = {"id": "done", "type": "end", "outcome": "approved"}
_END_NO = {"id": "rejected", "type": "end", "outcome": "rejected"}

LEAVE_ONE_LEVEL = {
    "nodes": [{"id": "start", "type": "start"},
              {"id": "hod", "type": "approval", "assignee": {"role": "hod"}, "sla_hours": 24},
              _ACT, _END_OK, _END_NO],
    "edges": [{"from": "start", "to": "hod"}, {"from": "hod", "to": "mark", "on": "approved"},
              {"from": "hod", "to": "rejected", "on": "rejected"}, {"from": "mark", "to": "done"}],
}
LEAVE_PRINCIPAL_OVER_3 = {
    "nodes": [{"id": "start", "type": "start"},
              {"id": "hod", "type": "approval", "assignee": {"role": "hod"}, "sla_hours": 24},
              {"id": "long", "type": "condition", "expr": "days > 3"},
              {"id": "principal", "type": "approval", "assignee": {"role": "principal"}, "sla_hours": 48},
              {"id": "notify", "type": "notification", "template": "leave_decision", "to": "starter"},
              _ACT, _END_OK, _END_NO],
    "edges": [{"from": "start", "to": "hod"}, {"from": "hod", "to": "long", "on": "approved"},
              {"from": "hod", "to": "rejected", "on": "rejected"},
              {"from": "long", "to": "principal", "on": "true"}, {"from": "long", "to": "mark", "on": "false"},
              {"from": "principal", "to": "mark", "on": "approved"}, {"from": "principal", "to": "rejected", "on": "rejected"},
              {"from": "mark", "to": "notify"}, {"from": "notify", "to": "done"}],
}

SAMPLE_REPORT = {"dataset": "enrollments", "fields": [], "group_by": ["section"], "aggregations": [{"fn": "count"}],
                 "sort": [{"field": "section", "dir": "asc"}], "limit": 100}


def _site(name: str, college: bool) -> list[dict]:
    courses = ([{"name": "B.Sc Computer Science", "description": "Three-year undergraduate programme"},
                {"name": "B.Com", "description": "Commerce with computer applications"}] if college else
               [{"name": "Classes 7-8 (CBSE)", "description": "Middle school with activity-based learning"}])
    return [
        {"path": "/", "title": name, "seo_description": f"{name} - admissions, academics and notices", "nav_order": 0,
         "blocks": [{"type": "hero", "title": name, "subtitle": "విద్యతో వికాసం | Growth through learning",
                     "cta_label": "Apply", "cta_href": "/admissions"},
                    {"type": "courses", "items": courses},
                    {"type": "notice", "title": "Admissions 2026-27", "body": "Applications are open (synthetic demo)."}]},
        {"path": "/contact", "title": "Contact", "seo_description": None, "nav_order": 1,
         "blocks": [{"type": "contact", "address": "Demo Road, Hyderabad, Telangana", "phone": "+91 90000 00000",
                     "email": "office@example.invalid"}]},
    ]


def seed(db: Session, tenants: dict[str, uuid.UUID]) -> None:
    for slug, graph in (("school-a", LEAVE_ONE_LEVEL), ("school-b", LEAVE_PRINCIPAL_OVER_3)):
        tid = tenants.get(slug)
        if tid is None or db.scalar(select(WorkflowDefinition).where(WorkflowDefinition.tenant_id == tid,
                                                                     WorkflowDefinition.key == "staff_leave")):
            continue
        d = WorkflowDefinition(tenant_id=tid, key="staff_leave", name="Staff leave approval", domain="people")
        db.add(d)
        db.flush()
        db.add(WorkflowVersion(tenant_id=tid, definition_id=d.id, version_no=1, graph=graph, status="published"))
    for slug in ("school-a", "school-b", "college-c"):
        tid = tenants.get(slug)
        if tid is None or db.scalar(select(ReportDefinition).where(ReportDefinition.tenant_id == tid,
                                                                   ReportDefinition.key == "section_strength")):
            continue
        r = ReportDefinition(tenant_id=tid, key="section_strength", name="Students per section", dataset="enrollments",
                             current_version=1)
        db.add(r)
        db.flush()
        db.add(ReportVersion(tenant_id=tid, report_id=r.id, version_no=1, spec=SAMPLE_REPORT))
    cc = tenants.get("college-c")
    if cc is not None and not db.scalar(select(TenantFeatureOverride).where(
            TenantFeatureOverride.tenant_id == cc, TenantFeatureOverride.feature_key == "studio.website")):
        # demo add-on: College C bought Website Studio on top of its plan
        db.add(TenantFeatureOverride(tenant_id=cc, feature_key="studio.website", mode="on",
                                     reason="Synthetic demo: Website Studio add-on"))
    for slug in ("school-a", "college-c"):
        tid = tenants.get(slug)
        if tid is None or db.scalar(select(SiteVersion).where(SiteVersion.tenant_id == tid)):
            continue
        t = db.get(Tenant, tid)
        pages = _site(t.name, slug.startswith("college"))
        for p in pages:
            db.add(SitePage(tenant_id=tid, **p))
        db.add(SiteVersion(tenant_id=tid, version_no=1, is_live=True, note="Seeded launch site",
                           snapshot={"institution": t.name, "pages": pages}))
    db.flush()
