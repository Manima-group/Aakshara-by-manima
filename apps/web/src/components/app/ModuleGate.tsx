"use client";

import type { ReactNode } from "react";
import { availability } from "@/lib/access";
import { routeBySlug } from "@/lib/module-routes";
import { useSession } from "@/lib/session";
import { DeniedState } from "@/design/states";

/** Deep links to disabled modules deny safely (the API enforces the same rule). */
export function ModuleGate({ slug, children }: { slug: string; children: ReactNode }) {
  const { caps, me } = useSession();
  const route = routeBySlug(slug);
  if (!route) return <DeniedState title="Page not found" detail="This workspace does not exist." />;
  const a = availability(route, caps, me.tenant?.edition);
  if (!a.ok) {
    return a.reason === "permission"
      ? <DeniedState title="Not permitted for your role" detail={a.detail} />
      : <DeniedState detail={a.detail} />;
  }
  return <>{children}</>;
}
