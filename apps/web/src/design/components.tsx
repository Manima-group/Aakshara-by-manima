"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { formatMinor, humanize } from "@/lib/format";

const STATUS_TONE: Record<string, [string, string]> = {
  enabled: ["badge-ok", "✓"], active: ["badge-ok", "✓"], paid: ["badge-ok", "✓"], committed: ["badge-ok", "✓"], published: ["badge-ok", "✓"],
  success: ["badge-ok", "✓"], verified: ["badge-ok", "✓"], live: ["badge-ok", "✓"], clean: ["badge-ok", "✓"], approved: ["badge-ok", "✓"],
  review: ["badge-warn", "…"], paused: ["badge-warn", "Ⅱ"], stopped: ["badge-bad", "■"], deprecated: ["badge-muted", "○"],
  disabled: ["badge-muted", "○"], draft: ["badge-muted", "○"], inherit: ["badge-muted", "○"], archived: ["badge-muted", "○"], not_in_plan: ["badge-muted", "○"],
  pending: ["badge-warn", "…"], pending_approval: ["badge-warn", "…"], trial: ["badge-warn", "…"], grace: ["badge-warn", "!"], sandbox: ["badge-warn", "S"],
  scheduled: ["badge-info", "⏱"], issued: ["badge-info", "•"], partially_paid: ["badge-warn", "½"], previewed: ["badge-info", "•"], degraded: ["badge-warn", "!"],
  blocked_dependency: ["badge-bad", "⛔"], blocked_edition: ["badge-muted", "⛔"], emergency_blocked: ["badge-bad", "⛔"], suspended: ["badge-bad", "⛔"],
  failure: ["badge-bad", "✕"], failed: ["badge-bad", "✕"], rejected: ["badge-bad", "✕"], cancelled: ["badge-bad", "✕"], withdrawn: ["badge-muted", "○"],
  not_configured: ["badge-muted", "○"], campus_disabled: ["badge-muted", "○"], void: ["badge-muted", "○"], locked: ["badge-info", "🔒"],
  closed: ["badge-warn", "…"], clear: ["badge-ok", "✓"], promoted: ["badge-ok", "↑"], retained: ["badge-warn", "↺"], completed: ["badge-info", "✓"], backlog: ["badge-warn", "↑!"], executed: ["badge-ok", "✓"], passed: ["badge-ok", "✓"], withheld: ["badge-warn", "!"], registration: ["badge-info", "•"], marks_entry: ["badge-warn", "✎"], moderation: ["badge-warn", "…"], open: ["badge-info", "•"], captured: ["badge-ok", "✓"], pending_clearance: ["badge-warn", "…"],
  present: ["badge-ok", "✓"], taken: ["badge-ok", "✓"], absent: ["badge-bad", "✕"], late: ["badge-warn", "⏱"], excused: ["badge-muted", "○"], leave: ["badge-muted", "L"], submitted: ["badge-info", "•"], enrolled: ["badge-ok", "✓"],
  sent: ["badge-ok", "✓"], delivered: ["badge-ok", "✓"], queued: ["badge-info", "⏱"], suppressed: ["badge-muted", "○"], retired: ["badge-muted", "○"],
  assigned: ["badge-info", "•"], resolved: ["badge-ok", "✓"], reopened: ["badge-warn", "↺"], expired: ["badge-muted", "○"],
  valid: ["badge-ok", "✓"], superseded: ["badge-muted", "↻"], reversed: ["badge-bad", "↩"], succeeded: ["badge-ok", "✓"], requested: ["badge-warn", "…"], disputed: ["badge-bad", "!"],
  applied: ["badge-info", "•"], shortlisted: ["badge-info", "★"], interview: ["badge-warn", "…"], offered: ["badge-warn", "✉"], accepted: ["badge-ok", "✓"], declined: ["badge-muted", "○"],
  registered: ["badge-ok", "✓"], refund_requested: ["badge-warn", "↩"], in_progress: ["badge-info", "⏱"], ordered: ["badge-info", "•"], billed: ["badge-ok", "✓"],
  clarify: ["badge-warn", "?"], answered: ["badge-ok", "✓"], refused: ["badge-bad", "✕"], denied: ["badge-bad", "⛔"], unavailable: ["badge-muted", "○"],
  staged: ["badge-info", "•"], dry_run_done: ["badge-info", "✓"], executing: ["badge-warn", "…"], cut_over: ["badge-ok", "✓"], running: ["badge-warn", "…"], done: ["badge-ok", "✓"],
  matched: ["badge-ok", "✓"], mismatch: ["badge-bad", "✕"], on_hold: ["badge-warn", "!"], posted: ["badge-ok", "✓"], reconciled: ["badge-ok", "✓"],
};

/** Status label with text + icon; colour is never the only signal. */
export function StatusBadge({ status, label }: { status: string | null | undefined; label?: string }) {
  const s = status ?? "unknown";
  const [cls, icon] = STATUS_TONE[s] ?? ["badge-info", "•"];
  return (
    <span className={`badge ${cls}`}>
      <span aria-hidden="true">{icon}</span>
      {label ?? humanize(s)}
    </span>
  );
}

export function MoneyText({ minor, currency = "INR" }: { minor: number | null | undefined; currency?: string }) {
  if (minor === null || minor === undefined) return <span className="num">—</span>;
  return <span className="num">{formatMinor(minor, currency)}</span>;
}

export function PageHead({ title, crumbs, actions, children }: { title: string; crumbs?: { href?: string; label: string }[]; actions?: ReactNode; children?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        {crumbs && (
          <nav aria-label="Breadcrumb" className="breadcrumbs">
            {crumbs.map((c, i) => (
              <span key={i}>
                {c.href ? <a href={c.href}>{c.label}</a> : c.label}
                {i < crumbs.length - 1 ? " / " : ""}
              </span>
            ))}
          </nav>
        )}
        <h1>{title}</h1>
        {children}
      </div>
      {actions && <div className="btn-row">{actions}</div>}
    </div>
  );
}

type FieldProps = {
  id: string;
  label: string;
  required?: boolean;
  error?: string;
  hint?: string;
  children: (a11y: { id: string; "aria-invalid": boolean; "aria-describedby"?: string; required?: boolean }) => ReactNode;
};

export function Field({ id, label, required, error, hint, children }: FieldProps) {
  const describedBy = [hint ? `${id}-hint` : null, error ? `${id}-err` : null].filter(Boolean).join(" ") || undefined;
  return (
    <div className="field">
      <label htmlFor={id}>
        {label} {required && <span className="req" aria-hidden="true">*</span>}
        {required && <span className="sr-only">(required)</span>}
      </label>
      {children({ id, "aria-invalid": !!error, "aria-describedby": describedBy, required })}
      {hint && <span id={`${id}-hint`} className="hint">{hint}</span>}
      {error && <span id={`${id}-err`} className="err">{error}</span>}
    </div>
  );
}

export function ErrorSummary({ errors }: { errors: Record<string, string> }) {
  const ref = useRef<HTMLDivElement>(null);
  const entries = Object.entries(errors);
  useEffect(() => {
    if (entries.length) ref.current?.focus();
  }, [entries.length]);
  if (!entries.length) return null;
  return (
    <div className="error-summary" role="alert" tabIndex={-1} ref={ref} aria-labelledby="err-summary-title">
      <h2 id="err-summary-title" style={{ fontSize: 16 }}>Please fix the following</h2>
      <ul>
        {entries.map(([k, v]) => (
          <li key={k}>
            <a href={`#${k}`}>{v}</a>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Warn before leaving a form with unsaved changes. */
export function useUnsavedGuard(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return;
    const h = (e: BeforeUnloadEvent) => {
      e.preventDefault();
    };
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirty]);
}

export function ConfirmDialog({
  open, title, body, confirmLabel = "Confirm", destructive, onConfirm, onCancel, children,
}: { open: boolean; title: string; body?: ReactNode; confirmLabel?: string; destructive?: boolean; onConfirm: () => void; onCancel: () => void; children?: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog ref={ref} className="confirm" aria-labelledby="confirm-title" onCancel={(e) => { e.preventDefault(); onCancel(); }}>
      <h2 id="confirm-title">{title}</h2>
      {body && <div style={{ marginBottom: 12 }}>{body}</div>}
      {children}
      <div className="btn-row" style={{ justifyContent: "flex-end", marginTop: 12 }}>
        <button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button>
        <button type="button" className={`btn btn-sm ${destructive ? "btn-danger" : "btn-primary"}`} onClick={onConfirm}>{confirmLabel}</button>
      </div>
    </dialog>
  );
}

export function ApprovalTimeline({ items }: { items: { at: string; actor?: string | null; action: string; reason?: string | null; outcome?: string }[] }) {
  if (!items.length) return <p className="meta">No history yet.</p>;
  return (
    <ol className="timeline">
      {items.map((i, n) => (
        <li key={n}>
          <strong>{humanize(i.action)}</strong> {i.outcome && <StatusBadge status={i.outcome} />}
          <div className="meta">{new Date(i.at).toLocaleString("en-IN")} {i.actor ? `· ${i.actor}` : ""}</div>
          {i.reason && <div>{i.reason}</div>}
        </li>
      ))}
    </ol>
  );
}

export function Tabs({ tabs, active, onChange, label }: { tabs: { id: string; label: string }[]; active: string; onChange: (id: string) => void; label: string }) {
  return (
    <div className="tabs" role="tablist" aria-label={label}>
      {tabs.map((t, i) => (
        <button
          key={t.id}
          role="tab"
          id={`tab-${t.id}`}
          aria-selected={active === t.id}
          aria-controls={active === t.id ? `panel-${t.id}` : undefined}
          tabIndex={active === t.id ? 0 : -1}
          onClick={() => onChange(t.id)}
          onKeyDown={(e) => {
            if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
              const n = (i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length;
              onChange(tabs[n].id);
              document.getElementById(`tab-${tabs[n].id}`)?.focus();
            }
          }}
          type="button"
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

/** Opens a short-lived authorised download link in a new tab; links are never cached or stored. */
export function FileViewer({ fetchLink, label = "Open file" }: { fetchLink: () => Promise<string>; label?: string }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  return (
    <span>
      <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={async () => {
        setBusy(true); setErr(null);
        try { window.open(await fetchLink(), "_blank", "noopener,noreferrer"); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
      }}>{label}</button>
      {err && <span className="err"> {err}</span>}
    </span>
  );
}
