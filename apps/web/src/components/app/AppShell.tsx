"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { availability } from "@/lib/access";
import { GROUP_ORDER, MODULE_ROUTES } from "@/lib/module-routes";
import { useSession } from "@/lib/session";

type NavItem = { href: string; label: string; group: string };

export function useNav(): NavItem[] {
  const { me, caps } = useSession();
  return useMemo(() => {
    if (me.is_platform) {
      return [
        { href: "/platform", label: "Overview", group: "Control Centre" },
        { href: "/platform/tenants", label: "Tenants", group: "Control Centre" },
        { href: "/platform/plans", label: "Plans & features", group: "Control Centre" },
        { href: "/platform/approvals", label: "Pending approvals", group: "Control Centre" },
        { href: "/platform/blocks", label: "Emergency blocks", group: "Control Centre" },
        { href: "/platform/billing", label: "Billing", group: "Commercial" },
        { href: "/platform/crm", label: "CRM pipeline", group: "Commercial" },
        { href: "/platform/support", label: "Support cases", group: "Operations" },
        { href: "/platform/audit", label: "Audit", group: "Operations" },
      ];
    }
    const selfLabel = me.roles.includes("guardian") ? "My children" : "My records";
    // Guardians/students only (no staff role): the portal is their whole app; staff module links would only redirect.
    if (me.roles.length > 0 && me.roles.every((r) => r === "guardian" || r === "student")) {
      const own: NavItem[] = [{ href: "/parent", label: selfLabel, group: "Overview" }];
      if (me.roles.includes("student") && caps?.features["lms.core"]?.state === "enabled" && caps.permissions.includes("lms.course.read")) {
        own.push({ href: "/parent/learn", label: "My courses", group: "Overview" });
      }
      if (me.roles.includes("student") && caps?.features["career.placements"]?.state === "enabled" && caps.permissions.includes("career.placement.apply")) {
        own.push({ href: "/parent/placements", label: "Placements", group: "Overview" });
      }
      return own;
    }
    const items: NavItem[] = [{ href: "/app", label: "Dashboard", group: "Overview" }];
    if (me.roles.includes("guardian") || me.roles.includes("student")) items.push({ href: "/parent", label: selfLabel, group: "Overview" });
    for (const r of MODULE_ROUTES) {
      if (availability(r, caps, me.tenant?.edition).ok) items.push({ href: `/app/${r.slug}`, label: r.label, group: r.group });
    }
    return items;
  }, [me, caps]);
}

const NAV_KEY = "aak.nav.collapsed";

function Sidebar({ open, onClose }: { open: boolean; onClose: () => void }) {
  const nav = useNav();
  const path = usePathname();
  const { me } = useSession();
  // Remember closed groups across reloads (per browser; no server state). The shell renders only after the
  // session loads on the client, so reading localStorage here cannot cause a hydration mismatch.
  const [collapsed, setCollapsed] = useState<Set<string>>(() => {
    if (typeof window === "undefined") return new Set();
    try { return new Set(JSON.parse(localStorage.getItem(NAV_KEY) ?? "[]") as string[]); } catch { return new Set(); }
  });
  const toggle = (g: string) => {
    const s = new Set(collapsed); if (s.has(g)) s.delete(g); else s.add(g); setCollapsed(s);
    try { localStorage.setItem(NAV_KEY, JSON.stringify([...s])); } catch { /* ignore */ }
  };
  const matches = (href: string) => path === href || (href !== "/app" && href !== "/platform" && path.startsWith(href + "/"));
  // Only the most specific match is current, so /parent/placements does not also light up /parent.
  const best = nav.map((n) => n.href).filter(matches).sort((a, b) => b.length - a.length)[0];
  const isCurrent = (href: string) => href === best;
  const groups = Array.from(new Set(nav.map((n) => n.group))).sort((a, b) => {
    const ia = GROUP_ORDER.indexOf(a), ib = GROUP_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  const pinGroup = groups[0];  // Overview (Dashboard, Inbox) / Control Centre: always shown as plain links
  // Parent-level rows (pinned links, single links, group headers) carry a letter icon; children are plain bulleted text.
  const icon = (t: string) => <span className="nav-ico" aria-hidden="true">{t.slice(0, 1)}</span>;
  const topLink = (n: NavItem) => (
    <li key={n.href}><Link href={n.href} className="nav-top" aria-current={isCurrent(n.href) ? "page" : undefined} onClick={onClose}>{icon(n.label)}<span>{n.label}</span></Link></li>
  );
  const childLink = (n: NavItem) => (
    <li key={n.href}><Link href={n.href} className="nav-child" aria-current={isCurrent(n.href) ? "page" : undefined} onClick={onClose}>{n.label}</Link></li>
  );
  return (
    <>
      <div className={`drawer-backdrop ${open ? "open" : ""}`} onClick={onClose} aria-hidden="true" />
      <aside className={`sidebar ${open ? "open" : ""}`} aria-label="Primary">
        <Link href={me.is_platform ? "/platform" : nav[0]?.href ?? "/app"} className="brand">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/icons/aakshara.svg" alt="" width={34} height={34} />
          <span>
            {me.is_platform ? "Manima Control Centre" : me.tenant?.edition === "college" ? "Aakshara Kalashala" : "Aakshara Pathashala"}
            <span className="brand-sub">{me.is_platform ? "Platform operations" : "by Manima"}</span>
          </span>
        </Link>
        <nav aria-label="Modules">
          <ul className="nav-pinned">{nav.filter((n) => n.group === pinGroup).map(topLink)}</ul>
          {groups.filter((g) => g !== pinGroup).map((g) => {
            const items = nav.filter((n) => n.group === g);
            if (items.length === 1) return <ul className="nav-single" key={g}>{topLink(items[0])}</ul>;
            const hasCurrent = items.some((n) => isCurrent(n.href));
            const isOpen = hasCurrent || !collapsed.has(g);
            const id = `grp-${g.replace(/\W/g, "")}`;
            return (
              <div className={`nav-group${hasCurrent ? " has-current" : ""}`} key={g}>
                <button type="button" aria-expanded={isOpen} aria-controls={id} disabled={hasCurrent}
                  title={hasCurrent ? "Contains the page you are on" : undefined} onClick={() => toggle(g)}>
                  {icon(g)}
                  <span className="nav-parent-label">{g}</span>
                  {!isOpen && <span className="nav-count">{items.length}</span>}
                  <span aria-hidden="true" className="nav-chev">{isOpen ? "▾" : "▸"}</span>
                </button>
                {isOpen && <ul id={id} className="nav-children">{items.map(childLink)}</ul>}
              </div>
            );
          })}
        </nav>
      </aside>
    </>
  );
}

function TopBar({ onMenu }: { onMenu: () => void }) {
  const { me, caps, logout } = useSession();
  const router = useRouter();
  const perms = caps?.permissions ?? [];
  const canCampuses = perms.includes("tenancy.campus.read");
  const canYears = perms.includes("academics.structure.read");
  const [campuses, setCampuses] = useState<{ id: string; name: string }[]>([]);
  const [years, setYears] = useState<{ id: string; code: string; status: string }[]>([]);
  const [campus, setCampus] = useState("");
  const [year, setYear] = useState("");
  const [q, setQ] = useState("");

  useEffect(() => {
    if (me.is_platform || !caps) return;
    if (canCampuses) api<{ id: string; name: string }[]>("/institution/campuses").then(setCampuses).catch(() => setCampuses([]));
    if (canYears) api<{ id: string; code: string; status: string }[]>("/academics/years").then((y) => {
      setYears(y);
      const active = y.find((x) => x.status === "active");
      if (active) setYear(active.id);
    }).catch(() => setYears([]));
  }, [me.is_platform, caps, canCampuses, canYears]);

  return (
    <header className="topbar">
      <button type="button" className="btn btn-ghost btn-sm menu-btn" onClick={onMenu} aria-label="Open navigation">☰ Menu</button>
      <strong style={{ color: "var(--navy)" }}>{me.is_platform ? "Manima Control Centre" : me.tenant?.name}</strong>
      {me.tenant?.is_demo && <span className="badge badge-warn">Demo data</span>}
      {!me.is_platform && me.memberships.length > 1 && (
        <label>
          <span className="sr-only">Switch institution</span>
          <select className="select" style={{ minHeight: 36 }} value={me.tenant?.slug} onChange={async (e) => {
            await api("/auth/switch", { body: { tenant_slug: e.target.value } });
            // Full reload on tenant switch so no state from the previous institution survives in memory.
            // eslint-disable-next-line @next/next/no-location-assign-relative-destination
            window.location.assign("/app");
          }}>
            {me.memberships.map((m) => <option key={m.tenant_slug} value={m.tenant_slug}>{m.tenant_name}</option>)}
          </select>
        </label>
      )}
      {campuses.length > 0 && (
        <label>
          <span className="sr-only">Campus</span>
          <select className="select" style={{ minHeight: 36 }} value={campus} onChange={(e) => setCampus(e.target.value)}>
            <option value="">All my campuses</option>
            {campuses.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
      )}
      {years.length > 0 && (
        <label>
          <span className="sr-only">Academic year</span>
          <select className="select" style={{ minHeight: 36 }} value={year} onChange={(e) => setYear(e.target.value)}>
            {years.map((y) => <option key={y.id} value={y.id}>{y.code}{y.status !== "active" ? ` (${y.status})` : ""}</option>)}
          </select>
        </label>
      )}
      <span className="spacer" />
      {!me.is_platform && !me.roles.every((r) => r === "guardian" || r === "student") && (
        <form role="search" onSubmit={(e) => { e.preventDefault(); if (q.trim()) router.push(`/app/students?q=${encodeURIComponent(q.trim())}`); }}>
          <label htmlFor="global-search" className="sr-only">Search students</label>
          <input id="global-search" className="input" style={{ minHeight: 36, width: 200 }} placeholder="Search students" value={q} onChange={(e) => setQ(e.target.value)} />
        </form>
      )}
      <a className="btn btn-ghost btn-sm" href="mailto:support@manima.example">Help</a>
      <span className="meta" title={me.user.email}>{me.user.name}</span>
      <button type="button" className="btn btn-ghost btn-sm" onClick={logout}>Sign out</button>
    </header>
  );
}

const SELF_SERVICE = new Set(["guardian", "student"]);

export function AppShell({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const { me } = useSession();
  const router = useRouter();
  const pathname = usePathname();
  // Role-appropriate default route (V4-03): guardians/students use the parent portal, not the staff app.
  const selfServiceOnly = pathname.startsWith("/app") && me.roles.length > 0 && me.roles.every((r) => SELF_SERVICE.has(r));
  useEffect(() => { if (selfServiceOnly) router.replace("/parent"); }, [selfServiceOnly, router]);
  if (selfServiceOnly) return null;
  return (
    <div className="shell">
      <Sidebar open={open} onClose={() => setOpen(false)} />
      <div>
        <TopBar onMenu={() => setOpen(true)} />
        <main id="main" className="main" tabIndex={-1}>{children}</main>
      </div>
    </div>
  );
}
