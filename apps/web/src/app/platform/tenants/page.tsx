"use client";

import Link from "next/link";
import { useState } from "react";
import { PageHead, StatusBadge } from "@/design/components";
import { DataTable } from "@/design/DataTable";
import { PCRUMB, type Tenant } from "@/components/platform/common";
import { humanize } from "@/lib/format";

export default function TenantsPage() {
  const [q, setQ] = useState("");
  return (
    <>
      <PageHead title="Institutions" crumbs={[PCRUMB, { label: "Institutions" }]} />
      <div className="filter-bar" role="search">
        <label htmlFor="tq">Search by name or slug</label>
        <input id="tq" className="input" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <DataTable<Tenant & Record<string, unknown>> endpoint="/platform/tenants" query={{ q: q || undefined }} caption="Institutions on the platform"
        rowKey={(r) => r.id} exportName="tenants" emptyTitle="No institutions match"
        columns={[
          { key: "name", label: "Institution", render: (r) => <Link href={`/platform/tenants/${r.id}`}>{r.name}</Link> },
          { key: "slug", label: "Slug" },
          { key: "edition", label: "Edition", render: (r) => humanize(r.edition) },
          { key: "lifecycle", label: "Lifecycle", render: (r) => <StatusBadge status={r.lifecycle} /> },
          { key: "is_demo", label: "Data", render: (r) => (r.is_demo ? <span className="badge badge-warn">Demo</span> : "Live") },
          { key: "config_version", label: "Config v" },
        ]} />
    </>
  );
}
