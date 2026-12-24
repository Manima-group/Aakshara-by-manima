"use client";

import { AlumniSelf } from "@/components/app/CareerExtras";
import { StudentPlacements } from "@/components/app/StudentPlacements";
import { PageHead } from "@/design/components";
import { DeniedState } from "@/design/states";
import { useSession } from "@/lib/session";

export default function Page() {
  const { caps } = useSession();
  const on = caps?.features["career.placements"]?.state === "enabled" && !!caps?.permissions.includes("career.placement.apply");
  return (
    <>
      <PageHead title="Placements" crumbs={[{ href: "/parent", label: "My records" }, { label: "Placements" }]}>
        <p className="muted">See placement drives you are eligible for, apply, and answer offers. Employers only see your name and headline while you allow profile sharing.</p>
      </PageHead>
      {caps && !on ? <DeniedState /> : caps ? <StudentPlacements /> : null}
      {caps?.features["career.alumni"]?.state === "enabled" && caps.permissions.includes("career.alumni.read") && <AlumniSelf />}
    </>
  );
}
