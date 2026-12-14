/** Role-based home selection: the server's roles + capabilities decide which stack a user sees. */
export type Persona = "teacher" | "guardian" | "student" | "staff" | "admin";

const ADMIN = ["institution_owner", "principal", "campus_admin"];

export function personaFor(roles: string[]): Persona {
  if (roles.some((r) => ADMIN.includes(r))) return "admin";
  if (roles.includes("faculty") || roles.includes("hod")) return "teacher";
  if (roles.includes("guardian")) return "guardian";
  if (roles.includes("student")) return "student";
  return "staff";
}

export type Tile = { key: string; label: string; feature: string; permission?: string; personas: Persona[] };

export const TILES: Tile[] = [
  { key: "attendance", label: "Take attendance", feature: "academics.attendance", permission: "academics.attendance.create", personas: ["teacher", "admin"] },
  { key: "timetable", label: "My timetable", feature: "academics.timetable", personas: ["teacher", "student"] },
  { key: "children", label: "My children", feature: "student.master", personas: ["guardian"] },
  { key: "fees", label: "Fees", feature: "finance.fees", personas: ["guardian", "student", "admin"] },
  { key: "transport", label: "Bus status", feature: "campus.transport", personas: ["guardian"] },
  { key: "notices", label: "Notices", feature: "connect.email", personas: ["teacher", "guardian", "student", "staff", "admin"] },
];
