export type Pool = { id: string; academic_year_id: string; campus_id: string; grade_id: string | null; program_id: string | null; category: string; capacity: number; reserved: number; filled: number; available: number; application_fee_minor: number; deposit_minor: number };
export type AppRow = { id: string; application_no: string; status: string; student_name: string; guardian_name: string | null; contact_email: string; seat_pool_id: string; submitted_at: string | null; version: number; student_id: string | null };
export type Lead = { id: string; student_name: string; contact_name: string; source: string; stage: string; created_at: string };
export type Structure = { edition: string; grades: { id: string; name: string }[]; programs: { id: string; code: string; name: string }[] };
export type Campus = { id: string; name: string };

/** The journey, in order. Each application status maps to the step it has reached. */
export const STEPS = [
  { key: "submitted", label: "Applied" },
  { key: "review", label: "Verified" },
  { key: "seat", label: "Seat held" },
  { key: "offer", label: "Offer approved" },
  { key: "accepted", label: "Accepted" },
  { key: "enrolled", label: "Enrolled" },
] as const;

export function stepIndex(status: string, hasReservation: boolean, offerStatus?: string): number {
  if (status === "enrolled") return 5;
  if (status === "accepted") return 4;
  if (status === "offered" || offerStatus === "issued") return 3;
  if (hasReservation) return 2;
  if (["shortlisted", "waitlisted", "under_review"].includes(status)) return 1;
  return 0;
}

export const poolLabel = (p: Pool | undefined, st?: Structure | null, campuses?: Campus[] | null) => {
  if (!p) return "—";
  const place = p.grade_id ? st?.grades.find((g) => g.id === p.grade_id)?.name : st?.programs.find((g) => g.id === p.program_id)?.code;
  const campus = campuses?.find((c) => c.id === p.campus_id)?.name;
  return `${place ?? "—"} · ${p.category}${campus ? ` · ${campus}` : ""}`;
};
