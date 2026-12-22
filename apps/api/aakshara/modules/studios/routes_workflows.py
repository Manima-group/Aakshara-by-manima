"""Workflow + Automation Studio APIs (V4-21)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ...core import idempotency
from ...core.access import Ctx, access
from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.scope import get_student
from ...core.text import clean_plain
from ..tenancy.models import Membership
from . import automation as auto
from . import workflows as wf
from .models import (
    AutomationRule,
    AutomationRun,
    WorkflowDefinition,
    WorkflowDelegation,
    WorkflowInstance,
    WorkflowTask,
    WorkflowTransitionEvent,
    WorkflowVersion,
)

router = APIRouter(prefix="/api/v1", tags=["workflow"])


# ============================ Definitions & versions ============================

class WorkflowIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,59}$")
    name: str = Field(min_length=2, max_length=200)
    domain: str = Field(default="general", pattern=r"^[a-z_]{2,40}$")


class GraphIn(BaseModel):
    graph: dict


def _defn(ctx: Ctx, key: str) -> WorkflowDefinition:
    d = ctx.db.scalar(select(WorkflowDefinition).where(WorkflowDefinition.key == key))
    if d is None:
        raise NotFound("Workflow not found")
    return d


def _ver(ctx: Ctx, d: WorkflowDefinition, n: int, lock: bool = False) -> WorkflowVersion:
    q = select(WorkflowVersion).where(WorkflowVersion.definition_id == d.id, WorkflowVersion.version_no == n)
    v = ctx.db.scalar(q.with_for_update() if lock else q)
    if v is None:
        raise NotFound("Workflow version not found")
    return v


@router.get("/workflows")
def list_workflows(ctx: Ctx = access("studio.workflow", "studio.workflow.read")):
    out = []
    for d in ctx.db.scalars(select(WorkflowDefinition).order_by(WorkflowDefinition.key)):
        vers = ctx.db.scalars(select(WorkflowVersion).where(WorkflowVersion.definition_id == d.id).order_by(WorkflowVersion.version_no))
        out.append({"id": str(d.id), "key": d.key, "name": d.name, "domain": d.domain,
                    "versions": [{"version_no": v.version_no, "status": v.status, "graph": v.graph,
                                  "created_by_me": v.created_by == ctx.user_id,
                                  "created_at": v.created_at.isoformat() if v.created_at else None} for v in vers]})
    return out


@router.get("/workflows/roles")
def assignable_roles(ctx: Ctx = access("studio.workflow", "studio.workflow.read")):
    """Roles a workflow step may be assigned to."""
    return sorted(wf.ASSIGNABLE_ROLES)


@router.get("/workflows/actions")
def list_actions(ctx: Ctx = access("studio.workflow", "studio.workflow.read")):
    return [{"key": k, "feature": a.feature, "description": a.description} for k, a in sorted(wf.WORKFLOW_ACTIONS.items())]


@router.post("/workflows", status_code=201)
def create_workflow(body: WorkflowIn, ctx: Ctx = access("studio.workflow", "studio.workflow.author")):
    if ctx.db.scalar(select(WorkflowDefinition).where(WorkflowDefinition.key == body.key)):
        raise Conflict("Workflow key already exists", code="duplicate_key")
    d = WorkflowDefinition(key=body.key, name=clean_plain(body.name), domain=body.domain, created_by=ctx.user_id)
    ctx.db.add(d)
    ctx.db.flush()
    ctx.audit("studio.workflow.create", "workflow_definition", d.id, after={"key": d.key})
    return {"id": str(d.id), "key": d.key}


@router.post("/workflows/{key}/validate")
def validate_workflow(key: str, body: GraphIn, ctx: Ctx = access("studio.workflow", "studio.workflow.author")):
    _defn(ctx, key)
    return wf.validate_graph(body.graph)


@router.post("/workflows/{key}/versions", status_code=201)
def create_version(key: str, body: GraphIn, ctx: Ctx = access("studio.workflow", "studio.workflow.author")):
    d = _defn(ctx, key)
    summary = wf.validate_graph(body.graph)
    n = (ctx.db.scalar(select(func.max(WorkflowVersion.version_no)).where(WorkflowVersion.definition_id == d.id)) or 0) + 1
    v = WorkflowVersion(definition_id=d.id, version_no=n, graph=body.graph, status="draft", created_by=ctx.user_id)
    ctx.db.add(v)
    ctx.db.flush()
    ctx.audit("studio.workflow.version", "workflow_version", v.id, after={"key": key, "version_no": n})
    return {"version_no": n, "status": "draft", "summary": summary}


@router.post("/workflows/{key}/versions/{n}/submit-review")
def submit_review(key: str, n: int, ctx: Ctx = access("studio.workflow", "studio.workflow.author")):
    v = _ver(ctx, _defn(ctx, key), n, lock=True)
    if v.status != "draft":
        raise Conflict("Only drafts can be sent for review", code="invalid_state")
    wf.validate_graph(v.graph)
    v.status = "review"
    ctx.audit("studio.workflow.review", "workflow_version", v.id)
    return {"version_no": n, "status": v.status}


@router.post("/workflows/{key}/versions/{n}/publish")
def publish_version(key: str, n: int, ctx: Ctx = access("studio.workflow", "studio.workflow.publish")):
    d = _defn(ctx, key)
    v = _ver(ctx, d, n, lock=True)
    if v.status != "review":
        raise Conflict("Only versions in review can be published", code="invalid_state")
    if v.created_by == ctx.user_id:
        raise Forbidden("The author cannot publish their own workflow version", code="maker_checker")
    wf.validate_graph(v.graph)
    for old in ctx.db.scalars(select(WorkflowVersion).where(WorkflowVersion.definition_id == d.id,
                                                            WorkflowVersion.status == "published").with_for_update()):
        old.status = "retired"
    ctx.db.flush()
    v.status, v.reviewed_by, v.published_by = "published", ctx.user_id, ctx.user_id
    ctx.audit("studio.workflow.publish", "workflow_version", v.id, after={"key": key, "version_no": n})
    return {"version_no": n, "status": v.status}


@router.post("/workflows/{key}/versions/{n}/retire")
def retire_version(key: str, n: int, ctx: Ctx = access("studio.workflow", "studio.workflow.publish")):
    v = _ver(ctx, _defn(ctx, key), n, lock=True)
    if v.status == "retired":
        raise Conflict("Already retired", code="invalid_state")
    v.status = "retired"
    ctx.audit("studio.workflow.retire", "workflow_version", v.id)
    return {"version_no": n, "status": v.status}


class SimulateIn(BaseModel):
    graph: dict | None = None
    data: dict = Field(default_factory=dict)


@router.post("/workflows/{key}/simulate")
def simulate(key: str, body: SimulateIn, ctx: Ctx = access("studio.workflow", "studio.workflow.author")):
    """Dry walk of the graph with sample data. Never creates tasks or executes actions."""
    d = _defn(ctx, key)
    graph = body.graph
    if graph is None:
        v = ctx.db.scalar(select(WorkflowVersion).where(WorkflowVersion.definition_id == d.id)
                          .order_by(WorkflowVersion.version_no.desc()))
        if v is None:
            raise NotFound("No version to simulate")
        graph = v.graph
    wf.validate_graph(graph)
    nodes = {n["id"]: n for n in graph["nodes"]}
    out: dict = {}
    for e in graph["edges"]:
        out.setdefault(e["from"], []).append(e)
    node = next(n["id"] for n in graph["nodes"] if n["type"] == "start")
    path = []
    for _ in range(wf.MAX_STEPS):
        n = nodes[node]
        step = {"node": node, "type": n["type"]}
        if n["type"] == "end":
            step["outcome"] = n.get("outcome")
            path.append(step)
            break
        on = None
        if n["type"] == "condition":
            try:
                on = "true" if wf.expr.evaluate(n["expr"], body.data) else "false"
            except wf.expr.ExprError as exc:
                raise Unprocessable(str(exc), code="simulation_failed") from exc
        elif n["type"] in ("approval", "parallel_approval"):
            on = "approved"
            step["approvers"] = [a.get("role") or a.get("relation") for a in (n.get("assignees") or [n.get("assignee") or {}])]
        elif n["type"] == "service_action":
            step["action"] = n["action"]
            step["would_execute"] = False
        path.append(step)
        node = wf._next(out, node, on)
    return {"path": path, "approvers": [a for s in path for a in s.get("approvers", [])]}


# ============================ Instances & decisions ============================

class StartIn(BaseModel):
    data: dict = Field(default_factory=dict)
    subject_type: Literal["student", "employee", "application", "self"] | None = None
    subject_id: uuid.UUID | None = None


def _inst_out(db, inst: WorkflowInstance) -> dict:
    tasks = db.scalars(select(WorkflowTask).where(WorkflowTask.instance_id == inst.id).order_by(WorkflowTask.created_at))
    v = db.get(WorkflowVersion, inst.version_id)
    return {"id": str(inst.id), "status": inst.status, "version": inst.version, "workflow_version": v.version_no,
            "current_nodes": inst.current_nodes, "data": inst.data,
            "tasks": [{"id": str(t.id), "node_id": t.node_id, "assignee_role": t.assignee_role,
                       "assignee_user_id": str(t.assignee_user_id) if t.assignee_user_id else None, "status": t.status,
                       "escalated": t.escalated, "due_at": t.due_at.isoformat() if t.due_at else None,
                       "decided_by": str(t.decided_by) if t.decided_by else None} for t in tasks]}


@router.post("/workflows/{key}/instances", status_code=201)
def start_instance(key: str, body: StartIn, ctx: Ctx = access("studio.workflow", "studio.workflow.start")):
    k = idempotency.key_from(ctx, required=False)
    payload = {"key": key, **body.model_dump(mode="json")}
    if k and (prior := idempotency.lookup(ctx, "workflow.start", k, payload)):
        return prior
    if body.subject_type == "student":
        if body.subject_id is None:
            raise Unprocessable("subject_id required", code="subject_required")
        get_student(ctx, body.subject_id)  # object-level check: guardians only their own child, staff only in scope
    data = {k2: v for k2, v in body.data.items() if isinstance(v, (str, int, float, bool)) and len(str(k2)) <= 60}
    data = {k2: clean_plain(v) if isinstance(v, str) else v for k2, v in data.items()}
    inst = wf.start(ctx.db, ctx.tenant_id, key, data, ctx.user_id, body.subject_type, body.subject_id)
    ctx.audit("studio.workflow.start", "workflow_instance", inst.id, after={"key": key})
    res = _inst_out(ctx.db, inst)
    if k:
        idempotency.store(ctx, "workflow.start", k, payload, res, 201)
    return res


def _instance(ctx: Ctx, instance_id: uuid.UUID, lock: bool = False) -> WorkflowInstance:
    q = select(WorkflowInstance).where(WorkflowInstance.id == instance_id)
    inst = ctx.db.scalar(q.with_for_update() if lock else q)
    if inst is None:
        raise NotFound("Workflow instance not found")
    return inst


def _may_view(ctx: Ctx, inst: WorkflowInstance) -> bool:
    if inst.started_by == ctx.user_id or ctx.principal.has("studio.workflow.read"):
        return True
    for t in ctx.db.scalars(select(WorkflowTask).where(WorkflowTask.instance_id == inst.id)):
        if t.assignee_role and wf.can_act(ctx.db, t, ctx.user_id, ctx.principal.roles):
            return True
    return False


@router.get("/workflows/instances/{instance_id}")
def get_instance(instance_id: uuid.UUID, ctx: Ctx = access("studio.workflow", "studio.workflow.start")):
    inst = _instance(ctx, instance_id)
    if not _may_view(ctx, inst):
        raise NotFound("Workflow instance not found")
    out = _inst_out(ctx.db, inst)
    out["history"] = [{"kind": e.kind, "node_id": e.node_id, "at": e.created_at.isoformat(), "detail": e.detail}
                      for e in ctx.db.scalars(select(WorkflowTransitionEvent).where(
                          WorkflowTransitionEvent.instance_id == inst.id).order_by(WorkflowTransitionEvent.created_at))]
    return out


@router.get("/workflows/tasks/mine")
def my_tasks(ctx: Ctx = access("studio.workflow", "studio.workflow.decide")):
    delegators = wf.active_delegators(ctx.db, ctx.user_id)
    roles = set(ctx.principal.roles)
    for frm in delegators:
        m = ctx.db.scalar(select(Membership).where(Membership.user_id == frm))
        roles |= set(m.roles or []) if m else set()
    q = (select(WorkflowTask, WorkflowInstance).join(WorkflowInstance, WorkflowInstance.id == WorkflowTask.instance_id)
         .where(WorkflowTask.status.in_(["open", "escalated"]), WorkflowInstance.status == "running",
                WorkflowTask.assignee_role.isnot(None)))
    out = []
    for t, inst in ctx.db.execute(q.order_by(WorkflowTask.created_at).limit(500)):
        if wf.can_act(ctx.db, t, ctx.user_id, list(roles)) and inst.started_by != ctx.user_id:
            out.append({"task_id": str(t.id), "instance_id": str(inst.id), "instance_version": inst.version,
                        "node_id": t.node_id, "status": t.status, "escalated": t.escalated,
                        "due_at": t.due_at.isoformat() if t.due_at else None, "data": inst.data})
    return out


class DecisionIn(BaseModel):
    task_id: uuid.UUID
    decision: Literal["approve", "reject"]
    expected_version: int = Field(ge=1)
    comment: str | None = Field(default=None, max_length=2000)


@router.post("/workflows/instances/{instance_id}/decisions")
def post_decision(instance_id: uuid.UUID, body: DecisionIn, ctx: Ctx = access("studio.workflow", "studio.workflow.decide")):
    key = idempotency.key_from(ctx)
    payload = {"instance_id": str(instance_id), **body.model_dump(mode="json")}
    if (prior := idempotency.lookup(ctx, "workflow.decision", key, payload)) is not None:
        return prior
    inst = _instance(ctx, instance_id, lock=True)  # serialises concurrent approvers
    # Feature re-check mid-run happens in access(); service actions re-check their own feature too.
    wf.decide(ctx.db, inst, body.task_id, body.decision, body.expected_version, ctx.user_id, ctx.principal.roles,
              clean_plain(body.comment) if body.comment else None)
    ctx.audit(f"studio.workflow.{body.decision}", "workflow_instance", inst.id, after={"task_id": str(body.task_id)})
    ctx.db.flush()
    res = _inst_out(ctx.db, inst)
    idempotency.store(ctx, "workflow.decision", key, payload, res)
    return res


class CancelIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/workflows/instances/{instance_id}/cancel")
def cancel_instance(instance_id: uuid.UUID, body: CancelIn, ctx: Ctx = access("studio.workflow", "studio.workflow.start")):
    inst = _instance(ctx, instance_id, lock=True)
    if inst.started_by != ctx.user_id and not ctx.principal.has("studio.workflow.publish"):
        raise Forbidden("Only the requester or a workflow administrator can cancel", code="not_allowed")
    wf.cancel(ctx.db, inst, ctx.user_id, clean_plain(body.reason))
    ctx.audit("studio.workflow.cancel", "workflow_instance", inst.id, reason=body.reason)
    return _inst_out(ctx.db, inst)


class DelegationIn(BaseModel):
    to_user_id: uuid.UUID
    valid_until: datetime
    reason: str = Field(min_length=3, max_length=500)


@router.post("/workflows/delegations", status_code=201)
def create_delegation(body: DelegationIn, ctx: Ctx = access("studio.workflow", "studio.workflow.decide")):
    until = body.valid_until if body.valid_until.tzinfo else body.valid_until.replace(tzinfo=UTC)
    now = datetime.now(UTC)
    if until <= now or until > now + timedelta(days=90):
        raise Unprocessable("Delegation must expire within 90 days", code="delegation_invalid")
    if body.to_user_id == ctx.user_id:
        raise Unprocessable("Cannot delegate to yourself", code="delegation_invalid")
    if ctx.db.scalar(select(Membership).where(Membership.user_id == body.to_user_id, Membership.status == "active")) is None:
        raise NotFound("Delegate not found")
    d = WorkflowDelegation(from_user_id=ctx.user_id, to_user_id=body.to_user_id, valid_until=until,
                           reason=clean_plain(body.reason), created_by=ctx.user_id)
    ctx.db.add(d)
    ctx.db.flush()
    ctx.audit("studio.workflow.delegate", "workflow_delegation", d.id, after={"to": str(body.to_user_id),
                                                                              "until": until.isoformat()})
    return {"id": str(d.id), "valid_until": until.isoformat()}


@router.post("/workflows/delegations/{delegation_id}/revoke")
def revoke_delegation(delegation_id: uuid.UUID, ctx: Ctx = access("studio.workflow", "studio.workflow.decide")):
    d = ctx.db.get(WorkflowDelegation, delegation_id)
    if d is None or d.from_user_id != ctx.user_id:
        raise NotFound("Delegation not found")
    d.revoked = True
    ctx.audit("studio.workflow.delegate_revoke", "workflow_delegation", d.id)
    return {"id": str(d.id), "revoked": True}


class EscalateIn(BaseModel):
    now: datetime | None = None  # test/ops clock override; never earlier than real time


@router.post("/workflows/escalations/run")
def run_escalations(body: EscalateIn, ctx: Ctx = access("studio.workflow", "studio.workflow.publish")):
    now = datetime.now(UTC)
    if body.now is not None:
        override = body.now if body.now.tzinfo else body.now.replace(tzinfo=UTC)
        now = max(now, override)
    res = wf.run_escalations(ctx.db, now)
    ctx.audit("studio.workflow.escalations", "workflow_task", None, after=res)
    return res


# ============================ Automation Studio ============================

class RuleIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,59}$")
    name: str = Field(min_length=2, max_length=200)
    trigger_topic: str = Field(max_length=120)
    condition: str | None = Field(default=None, max_length=500)
    actions: list[dict]
    bulk: bool = False
    max_runs_per_hour: int = Field(default=500, ge=1, le=10000)


def _rule(ctx: Ctx, rule_id: uuid.UUID, lock=False) -> AutomationRule:
    q = select(AutomationRule).where(AutomationRule.id == rule_id)
    r = ctx.db.scalar(q.with_for_update() if lock else q)
    if r is None:
        raise NotFound("Rule not found")
    return r


def _rule_out(r: AutomationRule) -> dict:
    return {"id": str(r.id), "key": r.key, "name": r.name, "trigger_topic": r.trigger_topic, "condition": r.condition,
            "actions": r.actions, "status": r.status, "emergency_stopped": r.emergency_stopped, "bulk": r.bulk}


@router.get("/automations")
def list_rules(ctx: Ctx = access("studio.automation", "studio.automation.read")):
    return [_rule_out(r) for r in ctx.db.scalars(select(AutomationRule).order_by(AutomationRule.key))]


@router.post("/automations", status_code=201)
def create_rule(body: RuleIn, ctx: Ctx = access("studio.automation", "studio.automation.author")):
    auto.validate_rule(body.trigger_topic, body.condition, body.actions)
    if ctx.db.scalar(select(AutomationRule).where(AutomationRule.key == body.key)):
        raise Conflict("Rule key already exists", code="duplicate_key")
    actions = [{k: (clean_plain(v) if isinstance(v, str) else v) for k, v in a.items()
                if k in ("type", "template", "to_role", "role", "title", "report_key")} for a in body.actions]
    r = AutomationRule(key=body.key, name=clean_plain(body.name), trigger_topic=body.trigger_topic, condition=body.condition,
                       actions=actions, bulk=body.bulk, max_runs_per_hour=body.max_runs_per_hour, created_by=ctx.user_id)
    ctx.db.add(r)
    ctx.db.flush()
    ctx.audit("studio.automation.create", "automation_rule", r.id, after={"key": r.key, "trigger": r.trigger_topic})
    return _rule_out(r)


@router.post("/automations/{rule_id}/publish")
def publish_rule(rule_id: uuid.UUID, ctx: Ctx = access("studio.automation", "studio.automation.publish")):
    r = _rule(ctx, rule_id, lock=True)
    if r.bulk and r.created_by == ctx.user_id:
        raise Forbidden("Bulk automation needs approval by someone other than the author", code="maker_checker")
    auto.validate_rule(r.trigger_topic, r.condition, r.actions)
    r.status, r.approved_by = "published", ctx.user_id
    ctx.audit("studio.automation.publish", "automation_rule", r.id)
    return _rule_out(r)


class StopIn(BaseModel):
    stopped: bool = True
    reason: str = Field(min_length=3, max_length=500)


@router.post("/automations/{rule_id}/emergency-stop")
def emergency_stop(rule_id: uuid.UUID, body: StopIn, ctx: Ctx = access("studio.automation", "studio.automation.publish")):
    r = _rule(ctx, rule_id, lock=True)
    r.emergency_stopped = body.stopped
    ctx.audit("studio.automation.emergency_stop", "automation_rule", r.id, after={"stopped": body.stopped}, reason=body.reason)
    return _rule_out(r)


class PreviewIn(BaseModel):
    payload: dict = Field(default_factory=dict)


@router.post("/automations/{rule_id}/preview")
def preview_rule(rule_id: uuid.UUID, body: PreviewIn, ctx: Ctx = access("studio.automation", "studio.automation.read")):
    """Recipient preview: who would be notified, without sending anything."""
    r = _rule(ctx, rule_id)
    matches = not r.condition or auto._safe_eval(r.condition, body.payload)
    recipients = []
    member_roles = [m.roles or [] for m in ctx.db.scalars(select(Membership).where(Membership.status == "active"))]
    for a in r.actions:
        role = a.get("to_role") or a.get("role")
        if role:
            recipients.append({"action": a["type"], "role": role, "count": sum(1 for rs in member_roles if role in rs)})
        elif a["type"] == "notify":
            recipients.append({"action": "notify", "role": None, "count": 1 if body.payload.get("user_id") else 0})
    return {"condition_matches": matches, "recipients": recipients,
            "total": sum(x["count"] for x in recipients) if matches else 0}


class EventIn(BaseModel):
    topic: str = Field(max_length=120)
    event_key: str = Field(max_length=120)
    data: dict = Field(default_factory=dict)
    depth: int = Field(default=0, ge=0, le=10)


@router.post("/automations/events")
def test_event(body: EventIn, ctx: Ctx = access("studio.automation", "studio.automation.publish")):
    """Fire a test event through the runtime (same checks as the outbox handler)."""
    if body.topic not in auto.ALLOWED_TRIGGERS:
        raise Unprocessable("Trigger is not an approved event", code="trigger_not_allowed")
    res = auto.dispatch_event(ctx.db, ctx.tenant_id, body.topic, body.event_key, body.data, depth=body.depth)
    ctx.audit("studio.automation.test_event", "automation_rule", None, after={"topic": body.topic, "results": res})
    return {"results": res}


@router.get("/automations/{rule_id}/runs")
def rule_runs(rule_id: uuid.UUID, ctx: Ctx = access("studio.automation", "studio.automation.read")):
    _rule(ctx, rule_id)
    return [{"dedupe_key": x.dedupe_key, "status": x.status, "depth": x.depth, "at": x.created_at.isoformat()}
            for x in ctx.db.scalars(select(AutomationRun).where(AutomationRun.rule_id == rule_id)
                                    .order_by(AutomationRun.created_at.desc()).limit(200))]


