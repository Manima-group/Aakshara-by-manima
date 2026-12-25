"""Workflow engine (V4-21): validated graphs, pinned versions, tasks, decisions, delegation, SLA escalation.

Approvals call registered domain command functions (WORKFLOW_ACTIONS) only; no arbitrary HTTP, no eval.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core.errors import Conflict, Forbidden, NotFound, Unprocessable
from ...core.outbox import emit
from . import expr
from .models import (
    WorkflowDefinition,
    WorkflowDelegation,
    WorkflowInstance,
    WorkflowTask,
    WorkflowTransitionEvent,
    WorkflowVersion,
)

NODE_TYPES = {"start", "condition", "task", "approval", "parallel_approval", "wait", "notification", "service_action", "end"}
ASSIGNABLE_ROLES = {"faculty", "principal", "institution_owner", "campus_admin", "hod", "accountant", "hr",
                    "exam_controller", "admission_counsellor", "admission_reviewer", "transport_manager", "hostel_warden", "librarian"}
MAX_STEPS = 200


@dataclass
class Action:
    fn: Callable[[Session, WorkflowInstance, dict], dict | None]
    feature: str | None
    description: str


WORKFLOW_ACTIONS: dict[str, Action] = {}


def workflow_action(key: str, feature: str | None = None, description: str = ""):
    def deco(fn):
        WORKFLOW_ACTIONS[key] = Action(fn, feature, description)
        return fn

    return deco


@workflow_action("record_outcome", description="Store approved outcome values on the instance")
def _record_outcome(db, inst, params):
    inst.outcome = {**(inst.outcome or {}), **{k: v for k, v in (params or {}).items() if isinstance(v, (str, int, bool))},
                    "recorded_at": datetime.now(UTC).isoformat()}
    return {"recorded": True}


@workflow_action("leave.mark_approved", feature="studio.workflow", description="Mark a leave request approved")
def _leave_approved(db, inst, params):
    inst.outcome = {**(inst.outcome or {}), "leave_status": "approved", "days": inst.data.get("days")}
    return {"leave_status": "approved"}


# ---------------- graph validation ----------------

def validate_graph(graph: dict) -> dict:
    errors: list[str] = []
    nodes = graph.get("nodes") if isinstance(graph, dict) else None
    edges = graph.get("edges") if isinstance(graph, dict) else None
    if not isinstance(nodes, list) or not isinstance(edges, list) or len(nodes) > 100:
        raise Unprocessable("Graph needs nodes and edges", code="graph_invalid")
    by_id: dict[str, dict] = {}
    for n in nodes:
        nid = str(n.get("id", ""))
        if not nid or nid in by_id or len(nid) > 60:
            errors.append(f"invalid or duplicate node id {nid!r}")
            continue
        if n.get("type") not in NODE_TYPES:
            errors.append(f"node {nid}: unknown type")
        by_id[nid] = n
    starts = [k for k, n in by_id.items() if n.get("type") == "start"]
    ends = [k for k, n in by_id.items() if n.get("type") == "end"]
    if len(starts) != 1:
        errors.append("exactly one start node required")
    if not ends:
        errors.append("at least one end node required")
    out: dict[str, list[dict]] = {k: [] for k in by_id}
    for e in edges:
        f, t = e.get("from"), e.get("to")
        if f not in by_id or t not in by_id:
            errors.append(f"edge references unknown node {f}->{t}")
            continue
        out[f].append(e)
    for k, n in by_id.items():
        typ = n.get("type")
        outs = out.get(k, [])
        if typ != "end" and not outs:
            errors.append(f"node {k}: dead end (no outgoing edge)")
        if typ == "end" and outs:
            errors.append(f"node {k}: end node cannot have outgoing edges")
        if typ == "condition":
            try:
                expr.parse(n.get("expr", ""))
            except expr.ExprError as exc:
                errors.append(f"node {k}: {exc}")
            if {e.get("on") for e in outs} != {"true", "false"}:
                errors.append(f"node {k}: condition needs 'true' and 'false' edges")
        if typ in ("approval", "task"):
            a = n.get("assignee") or {}
            if a.get("role") not in ASSIGNABLE_ROLES:
                errors.append(f"node {k}: missing or invalid approver role")
            if typ == "approval" and {e.get("on") for e in outs} - {"approved", "rejected"}:
                errors.append(f"node {k}: approval edges must be 'approved'/'rejected'")
            if typ == "approval" and "approved" not in {e.get("on") for e in outs}:
                errors.append(f"node {k}: approval needs an 'approved' edge")
        if typ == "parallel_approval":
            roles = [a.get("role") for a in n.get("assignees") or []]
            if not roles or any(r not in ASSIGNABLE_ROLES for r in roles):
                errors.append(f"node {k}: parallel approval needs valid approver roles")
            q = n.get("quorum", len(roles))
            if not isinstance(q, int) or not 1 <= q <= max(len(roles), 1):
                errors.append(f"node {k}: invalid quorum")
        if typ == "service_action" and n.get("action") not in WORKFLOW_ACTIONS:
            errors.append(f"node {k}: action is not a registered domain command")
        if typ == "wait" and not isinstance(n.get("hours"), (int, float)):
            errors.append(f"node {k}: wait needs hours")
        if typ == "end" and n.get("outcome") not in ("approved", "rejected", "completed"):
            errors.append(f"node {k}: end outcome must be approved|rejected|completed")
    # cycles (DAG required) and reachability
    state: dict[str, int] = {}

    def dfs(k: str) -> bool:
        state[k] = 1
        for e in out.get(k, []):
            t = e["to"]
            if state.get(t) == 1 or (state.get(t) is None and dfs(t)):
                return True
        state[k] = 2
        return False

    if starts and dfs(starts[0]):
        errors.append("graph contains a cycle")
    if starts:
        unreachable = set(by_id) - set(state)
        if unreachable:
            errors.append(f"unreachable nodes: {sorted(unreachable)}")
    if errors:
        raise Unprocessable("Workflow graph is invalid", code="graph_invalid", details=errors)
    return graph


# ---------------- runtime ----------------

def _now() -> datetime:
    return datetime.now(UTC)


def _event(db: Session, inst: WorkflowInstance, kind: str, node_id=None, actor=None, **detail):
    db.add(WorkflowTransitionEvent(tenant_id=inst.tenant_id, instance_id=inst.id, kind=kind, node_id=node_id,
                                   actor_user_id=actor, detail=detail))


def _graph(db: Session, inst: WorkflowInstance) -> tuple[dict, dict]:
    v = db.get(WorkflowVersion, inst.version_id)
    nodes = {n["id"]: n for n in v.graph["nodes"]}
    out: dict[str, list] = {}
    for e in v.graph["edges"]:
        out.setdefault(e["from"], []).append(e)
    return nodes, out


def _next(out: dict, node_id: str, on: str | None = None) -> str:
    for e in out.get(node_id, []):
        if on is None or e.get("on") == on or (e.get("on") is None and on in ("completed",)):
            return e["to"]
    raise Unprocessable(f"No transition from {node_id} on {on}", code="transition_missing")


def _feature_enabled(db: Session, tenant_id, key: str) -> bool:
    from ..entitlements.resolver import resolve

    eff = resolve(db, tenant_id).get(key)
    return bool(eff and eff.enabled)


def _resolve_assignee(db: Session, inst: WorkflowInstance, spec: dict) -> uuid.UUID | None:
    if spec.get("relation") == "class_teacher" and inst.subject_type == "student" and inst.subject_id:
        from ..academics.models import Enrollment, Section

        return db.scalar(select(Section.class_teacher_user_id).join(Enrollment, Enrollment.section_id == Section.id)
                         .where(Enrollment.student_id == inst.subject_id, Enrollment.status == "active"))
    return None


def _make_task(db, inst, node_id, spec, sla_hours=None):
    due = _now() + timedelta(hours=sla_hours) if sla_hours else None
    t = WorkflowTask(tenant_id=inst.tenant_id, instance_id=inst.id, node_id=node_id, assignee_role=spec.get("role"),
                     assignee_user_id=_resolve_assignee(db, inst, spec), due_at=due)
    db.add(t)
    return t


def advance(db: Session, inst: WorkflowInstance, node_id: str, actor=None) -> None:
    nodes, out = _graph(db, inst)
    steps = 0
    while True:
        steps += 1
        if steps > MAX_STEPS:
            inst.status = "failed"
            _event(db, inst, "failed", node_id, actor, reason="step limit")
            return
        n = nodes[node_id]
        typ = n["type"]
        _event(db, inst, "entered", node_id, actor, type=typ)
        if typ == "start":
            node_id = _next(out, node_id)
        elif typ == "condition":
            try:
                ok = expr.evaluate(n["expr"], inst.data or {})
            except expr.ExprError as exc:
                inst.status = "failed"
                _event(db, inst, "failed", node_id, actor, reason=str(exc))
                return
            node_id = _next(out, node_id, "true" if ok else "false")
        elif typ == "notification":
            if inst.status == "running":
                emit(db, "connect.notify", f"wf:{inst.id}:{node_id}",
                     {"template": n.get("template", "workflow_update"), "to": n.get("to", "starter"),
                      "instance_id": str(inst.id), "user_id": str(inst.started_by) if inst.started_by else None},
                     tenant_id=inst.tenant_id)
            node_id = _next(out, node_id)
        elif typ == "service_action":
            act = WORKFLOW_ACTIONS.get(n["action"])
            if inst.status != "running":
                raise Conflict("Cancelled or finished workflows cannot execute actions", code="workflow_not_running")
            if act is None or (act.feature and not _feature_enabled(db, inst.tenant_id, act.feature)):
                inst.status = "failed"
                _event(db, inst, "action_blocked", node_id, actor, action=n.get("action"))
                return
            res = act.fn(db, inst, n.get("params") or {})
            _event(db, inst, "action_executed", node_id, actor, action=n["action"], result=res or {})
            node_id = _next(out, node_id)
        elif typ in ("approval", "task"):
            _make_task(db, inst, node_id, n.get("assignee") or {}, n.get("sla_hours"))
            inst.current_nodes = [node_id]
            return
        elif typ == "parallel_approval":
            for a in n["assignees"]:
                _make_task(db, inst, node_id, a, n.get("sla_hours"))
            inst.current_nodes = [node_id]
            return
        elif typ == "wait":
            t = WorkflowTask(tenant_id=inst.tenant_id, instance_id=inst.id, node_id=node_id, assignee_role=None,
                             due_at=_now() + timedelta(hours=float(n["hours"])))
            db.add(t)
            inst.current_nodes = [node_id]
            return
        elif typ == "end":
            inst.status = {"approved": "approved", "rejected": "rejected"}.get(n["outcome"], "completed")
            inst.current_nodes = []
            _event(db, inst, "ended", node_id, actor, outcome=n["outcome"])
            return


def start(db: Session, tenant_id, key: str, data: dict, started_by, subject_type=None, subject_id=None) -> WorkflowInstance:
    d = db.scalar(select(WorkflowDefinition).where(WorkflowDefinition.key == key))
    if d is None:
        raise NotFound("Workflow not found")
    v = db.scalar(select(WorkflowVersion).where(WorkflowVersion.definition_id == d.id, WorkflowVersion.status == "published"))
    if v is None:
        raise Conflict("Workflow has no published version", code="workflow_not_published")
    inst = WorkflowInstance(tenant_id=tenant_id, definition_id=d.id, version_id=v.id, data=data, started_by=started_by,
                            subject_type=subject_type, subject_id=subject_id, status="running", created_by=started_by)
    db.add(inst)
    db.flush()
    start_node = next(n["id"] for n in v.graph["nodes"] if n["type"] == "start")
    _event(db, inst, "started", start_node, started_by, version_no=v.version_no)
    advance(db, inst, start_node, started_by)
    db.flush()
    return inst


def active_delegators(db: Session, user_id) -> set:
    now = _now()
    return {d.from_user_id for d in db.scalars(select(WorkflowDelegation).where(
        WorkflowDelegation.to_user_id == user_id, WorkflowDelegation.revoked.is_(False),
        WorkflowDelegation.valid_until > now))}


def can_act(db: Session, task: WorkflowTask, user_id, roles: list[str]) -> bool:
    from ..tenancy.models import Membership

    if task.assignee_user_id is not None:
        return task.assignee_user_id == user_id or task.assignee_user_id in active_delegators(db, user_id)
    if task.assignee_role in roles:
        return True
    for frm in active_delegators(db, user_id):
        m = db.scalar(select(Membership).where(Membership.user_id == frm))
        if m and task.assignee_role in (m.roles or []):
            return True
    return False


def decide(db: Session, inst: WorkflowInstance, task_id: uuid.UUID, decision: str, expected_version: int,
           actor, roles: list[str], comment: str | None) -> WorkflowInstance:
    if inst.status != "running":
        raise Conflict("Workflow is not running", code="workflow_not_running")
    if inst.version != expected_version:
        raise Conflict("Workflow changed; reload and retry", code="stale_version", details={"current_version": inst.version})
    task = db.get(WorkflowTask, task_id, with_for_update=True)
    if task is None or task.instance_id != inst.id or task.assignee_role is None:
        raise NotFound("Task not found")
    if task.status not in ("open", "escalated"):
        raise Conflict("Task already decided", code="task_closed")
    if actor == inst.started_by:
        raise Forbidden("You cannot approve your own request", code="self_approval_forbidden")
    if not can_act(db, task, actor, roles):
        raise Forbidden("You are not an approver for this task", code="not_assignee")
    if decision not in ("approve", "reject"):
        raise Unprocessable("decision must be approve|reject", code="invalid_decision")
    task.status = "approved" if decision == "approve" else "rejected"
    task.decided_by, task.decided_at, task.comment = actor, _now(), comment
    inst.version += 1
    _event(db, inst, "decision", task.node_id, actor, decision=decision, task_id=str(task.id), comment=comment)
    nodes, out = _graph(db, inst)
    node = nodes[task.node_id]
    if node["type"] == "parallel_approval":
        siblings = list(db.scalars(select(WorkflowTask).where(WorkflowTask.instance_id == inst.id,
                                                              WorkflowTask.node_id == task.node_id)))
        approved = sum(1 for t in siblings if t.status == "approved")
        open_ = [t for t in siblings if t.status in ("open", "escalated")]
        quorum = node.get("quorum", len(siblings))
        if approved >= quorum:
            for t in open_:
                t.status = "skipped"
            advance(db, inst, _next(out, task.node_id, "approved"), actor)
        elif approved + len(open_) < quorum:
            for t in open_:
                t.status = "skipped"
            advance(db, inst, _next(out, task.node_id, "rejected"), actor)
        return inst
    on = "approved" if decision == "approve" else "rejected"
    if node["type"] == "task":
        on = None
    advance(db, inst, _next(out, task.node_id, on), actor)
    return inst


def cancel(db: Session, inst: WorkflowInstance, actor, reason: str) -> None:
    if inst.status != "running":
        raise Conflict("Workflow is not running", code="workflow_not_running")
    inst.status = "cancelled"
    inst.version += 1
    for t in db.scalars(select(WorkflowTask).where(WorkflowTask.instance_id == inst.id, WorkflowTask.status.in_(["open", "escalated"]))):
        t.status = "cancelled"
    _event(db, inst, "cancelled", None, actor, reason=reason)


def run_escalations(db: Session, now: datetime | None = None) -> dict:
    now = now or _now()
    escalated = timers = 0
    for t in db.scalars(select(WorkflowTask).where(WorkflowTask.status.in_(["open", "escalated"]), WorkflowTask.due_at.isnot(None),
                                                   WorkflowTask.due_at <= now).with_for_update(skip_locked=True)):
        inst = db.get(WorkflowInstance, t.instance_id)
        if inst.status != "running":
            continue
        nodes, out = _graph(db, inst)
        node = nodes[t.node_id]
        if node["type"] == "wait":
            t.status = "approved"
            advance(db, inst, _next(out, t.node_id), None)
            timers += 1
            continue
        if t.escalated:
            continue
        t.escalated, t.status = True, "escalated"
        t.assignee_role = node.get("escalate_to_role", "principal")
        t.assignee_user_id = None
        t.due_at = now + timedelta(hours=node.get("sla_hours") or 24)
        _event(db, inst, "escalated", t.node_id, None, to_role=t.assignee_role)
        emit(db, "connect.notify", f"wf-escalation:{t.id}", {"template": "workflow_escalated", "to_role": t.assignee_role,
                                                             "instance_id": str(inst.id)}, tenant_id=inst.tenant_id)
        escalated += 1
    return {"escalated": escalated, "timers_fired": timers}
