"use client";

import { use } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ModuleWorkspace } from "@/components/app/ModuleWorkspace";
import { DeniedState } from "@/design/states";
import { routeBySlug } from "@/lib/module-routes";

export default function Page({ params }: { params: Promise<{ module: string }> }) {
  const { module: slug } = use(params);
  const route = routeBySlug(slug);
  if (!route || !route.workspace) return <DeniedState title="Page not found" detail="This workspace does not exist in this build." />;
  return <ModuleGate slug={slug}><ModuleWorkspace route={route} /></ModuleGate>;
}
