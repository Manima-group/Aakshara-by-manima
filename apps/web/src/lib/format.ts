const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2 });

/** Integer minor units -> currency string. Never uses float arithmetic on stored values beyond display division. */
export function formatMinor(minor: number, currency = "INR"): string {
  if (currency !== "INR") return `${currency} ${(minor / 100).toFixed(2)}`;
  return inr.format(minor / 100);
}

export function formatDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return isNaN(d.getTime()) ? iso : d.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
}

export function formatDate(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-IN", { dateStyle: "medium" });
}

export function humanize(s: string): string {
  return s.replace(/[_.]/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Class name for pickers: next year's draft classes carry their year so they are not confused with this year's. */
export function sectionLabel(s: { name: string; year?: string; year_status?: string }): string {
  return s.year_status && s.year_status !== "active" ? `${s.name} (${s.year}, ${s.year_status === "draft" ? "next year" : s.year_status})` : s.name;
}
