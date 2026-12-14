"use client";

import { useState } from "react";
import { DataTable, type TableColumn } from "@/design/DataTable";
import { PageHead } from "@/design/components";
import { EmptyState } from "@/design/states";
import type { ModuleRoute } from "@/lib/module-routes";
import { useApi } from "@/lib/useApi";

type Option = Record<string, unknown> & { id: string };

/**
 * Generic list workspace for modules delivered by parallel workstreams. It calls the expected endpoint and
 * renders whatever the API returns; a 404 shows "Not available in this build". No placeholder data is shown.
 * When the route declares a picker, the list is fetched only after the required filter is chosen.
 */
export function ModuleWorkspace({ route }: { route: ModuleRoute }) {
  const picker = route.picker;
  const options = useApi<Option[]>(picker ? picker.source : null);
  const [picked, setPicked] = useState("");
  const ready = !picker || !!picked;
  return (
    <>
      <PageHead title={route.label} crumbs={[{ href: "/app", label: "Home" }, { label: route.group }, { label: route.label }]}>
        {route.description && <p className="muted">{route.description}</p>}
      </PageHead>
      {picker && (
        <div className="field" style={{ maxWidth: 360, marginBottom: 16 }}>
          <label htmlFor={`pick-${route.slug}`}>{picker.label}</label>
          <select id={`pick-${route.slug}`} value={picked} onChange={(e) => setPicked(e.target.value)}>
            <option value="">Choose {picker.label.toLowerCase()}</option>
            {(options.data ?? []).map((o) => (
              <option key={o.id} value={o.id}>{String(o[picker.optionLabel] ?? o.id)}</option>
            ))}
          </select>
        </div>
      )}
      {route.endpoint && route.columns ? (
        ready ? (
          <DataTable
            endpoint={route.endpoint}
            query={picker ? { [picker.param]: picked } : undefined}
            columns={route.columns as TableColumn<Record<string, unknown>>[]}
            caption={`${route.label} records`}
            searchable
            exportName={route.slug}
            emptyTitle={`No ${route.label.toLowerCase()} records yet`}
          />
        ) : (
          <EmptyState title={`Choose a ${picker!.label.toLowerCase()}`}>Records are listed per {picker!.label.toLowerCase()}.</EmptyState>
        )
      ) : (
        <EmptyState title="Not available in this build">This workspace has no list endpoint configured.</EmptyState>
      )}
    </>
  );
}
