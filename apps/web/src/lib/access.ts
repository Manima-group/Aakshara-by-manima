import type { Capabilities } from "./types";
import type { ModuleRoute } from "./module-routes";

export type Availability = { ok: true } | { ok: false; reason: "feature" | "permission" | "edition"; detail: string };

/** UI hint only — the API re-checks every request (default deny on the server). */
export function availability(route: ModuleRoute, caps: Capabilities | null, edition?: string): Availability {
  if (!caps) return { ok: false, reason: "permission", detail: "Not signed in" };
  if (route.edition && edition && route.edition !== edition) {
    const f = route.features.map((k) => caps.features[k]).find(Boolean);
    if (!f || f.state !== "enabled") return { ok: false, reason: "edition", detail: `Available in the ${route.edition} edition` };
  }
  const feats = route.features.map((k) => ({ k, f: caps.features[k] }));
  const enabled = feats.some(({ f }) => f?.state === "enabled");
  if (!enabled) {
    const first = feats.find(({ f }) => f) ?? feats[0];
    return { ok: false, reason: "feature", detail: first?.f ? `${first.f.name}: ${first.f.state.replace(/_/g, " ")} (${first.f.reason})` : "Not enabled" };
  }
  // An empty permission list means "any staff member" (the API applies role/assignee filtering itself).
  const perm = route.permissions.length === 0 || route.permissions.some((p) => caps.permissions.includes(p));
  if (!perm) return { ok: false, reason: "permission", detail: "Your role does not include this workspace" };
  return { ok: true };
}
