"use client";

import { DataTable, type TableColumn } from "@/design/DataTable";
import { PageHead } from "@/design/components";
import { EmptyState } from "@/design/states";
import type { ModuleRoute } from "@/lib/module-routes";

/**
 * Generic list workspace for modules delivered by parallel workstreams. It calls the expected endpoint and
 * renders whatever the API returns; a 404 shows "Not available in this build". No placeholder data is shown.
 */
export function ModuleWorkspace({ route }: { route: ModuleRoute }) {
  return (
    <>
      <PageHead title={route.label} crumbs={[{ href: "/app", label: "Home" }, { label: route.group }, { label: route.label }]}>
        {route.description && <p className="muted">{route.description}</p>}
      </PageHead>
      {route.endpoint && route.columns ? (
        <DataTable
          endpoint={route.endpoint}
          columns={route.columns as TableColumn<Record<string, unknown>>[]}
          caption={`${route.label} records`}
          searchable
          exportName={route.slug}
          emptyTitle={`No ${route.label.toLowerCase()} records yet`}
        />
      ) : (
        <EmptyState title="Not available in this build">This workspace has no list endpoint configured.</EmptyState>
      )}
    </>
  );
}
