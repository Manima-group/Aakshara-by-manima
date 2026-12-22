"use client";

import Link from "next/link";
import { useMemo, useRef, useState } from "react";
import { GROUP_ORDER, MODULE_ROUTES } from "@/lib/module-routes";
import { useNav } from "./AppShell";

/** Friendly names for the dashboard groups (sidebar keeps the short names). */
const GROUP_TITLE: Record<string, string> = {
  Overview: "My work", Students: "Students", Admissions: "Admissions", Academics: "Teaching & attendance", Exams: "Exams & results",
  Learning: "Learning (LMS)", Finance: "Fees & finance", Documents: "Documents", People: "Staff & payroll", Campus: "Campus services",
  Career: "Placements & research", Studios: "Reports & studios", Migration: "Data migration", Connect: "Messages & help", Settings: "Settings",
};
const GROUP_HINT: Record<string, string> = {
  Overview: "Inbox and approvals waiting for you", Students: "Add, find and update students", Admissions: "Enquiries and applications",
  Academics: "Years, sections, teachers, attendance, timetable", Exams: "Exams, marks and results", Learning: "Courses and lessons",
  Finance: "Invoices, counter, payments, receipts", Documents: "Receipt and certificate templates", People: "Employees and payroll",
  Campus: "Transport, hostel, library, gate, clinic", Career: "Placement drives and OBE", Studios: "Reports, forms and workflows",
  Migration: "Import data from old systems", Connect: "Notices, messages, helpdesk", Settings: "Staff roles, modules, branding, audit",
};
/** Direct "do it now" shortcuts shown first inside a group, when the user can open that module. */
const SHORTCUTS: Record<string, { label: string; href: string; hint: string }[]> = {
  students: [{ label: "Add a student", href: "/app/students/new", hint: "New admission record" }],
  academics: [{ label: "Add section / assign teacher", href: "/app/academics", hint: "Sections & teachers tab" }],
  members: [{ label: "Invite a staff member", href: "/app/members", hint: "Send an invite with roles" }],
  entitlements: [{ label: "Request a module", href: "/app/entitlements", hint: "Ask Manima to switch a feature on" }],
};
const order = (g: string) => { const i = GROUP_ORDER.indexOf(g); return i < 0 ? 99 : i; };

type Action = { label: string; href: string; hint?: string; primary?: boolean };

export function QuickActions() {
  const nav = useNav();
  const [open, setOpen] = useState<string | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  const groups = useMemo(() => {
    const m = new Map<string, Action[]>();
    for (const n of nav) {
      if (n.href === "/app") continue;
      const slug = n.href.replace("/app/", "");
      const route = MODULE_ROUTES.find((r) => r.slug === slug);
      const list = m.get(n.group) ?? [];
      for (const s of SHORTCUTS[slug] ?? []) list.unshift({ ...s, primary: true });
      list.push({ label: n.label, href: n.href, hint: route?.description ? undefined : `Open ${n.label.toLowerCase()}` });
      m.set(n.group, list);
    }
    return Array.from(m.entries()).sort((a, b) => order(a[0]) - order(b[0]));
  }, [nav]);

  if (!groups.length) return null;
  const choose = (g: string) => {
    setOpen(g);
    requestAnimationFrame(() => panelRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
  };
  const current = groups.find(([g]) => g === open);

  return (
    <section aria-labelledby="qa-h" className="qa">
      <h2 id="qa-h" className="h3">Quick actions</h2>
      <p className="small muted">Pick an area, then choose what you want to do. Only areas your role and plan allow are shown.</p>
      <ul className="qa-grid">
        {groups.map(([g, actions]) => (
          <li key={g}><button type="button" className="qa-tile" aria-pressed={open === g} aria-controls={open === g ? "qa-panel" : undefined} onClick={() => choose(g)}>
            <span className="qa-icon" aria-hidden="true">{(GROUP_TITLE[g] ?? g).slice(0, 1)}</span>
            <span className="qa-title">{GROUP_TITLE[g] ?? g}</span>
            <span className="qa-hint">{GROUP_HINT[g] ?? ""}</span>
            <span className="qa-count">{actions.length} {actions.length === 1 ? "action" : "actions"}</span>
          </button></li>
        ))}
      </ul>
      {current && (
        <div id="qa-panel" ref={panelRef} className="qa-panel" role="region" aria-labelledby="qa-panel-h">
          <div className="qa-tabs" role="group" aria-label="Switch area">
            {groups.map(([g]) => (
              <button key={g} type="button" aria-pressed={g === open} className="qa-tab" onClick={() => setOpen(g)}>{GROUP_TITLE[g] ?? g}</button>
            ))}
          </div>
          <div className="qa-panel-head">
            <h3 id="qa-panel-h" className="h4">{GROUP_TITLE[current[0]] ?? current[0]}</h3>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(null)}>Close</button>
          </div>
          <ul className="qa-actions">
            {current[1].map((a) => (
              <li key={a.label + a.href}>
                <Link href={a.href} className={a.primary ? "qa-action qa-action-primary" : "qa-action"}>
                  <span className="qa-action-label">{a.label}</span>
                  {a.hint && <span className="qa-action-hint">{a.hint}</span>}
                  <span className="qa-arrow" aria-hidden="true">→</span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
