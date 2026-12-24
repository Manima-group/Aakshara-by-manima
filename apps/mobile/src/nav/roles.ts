/** Role-based home selection: the server's roles + capabilities decide which stack a user sees. */
export type Persona = "teacher" | "guardian" | "student" | "driver" | "staff" | "admin";

const ADMIN = ["institution_owner", "principal", "campus_admin"];

export function personaFor(roles: string[]): Persona {
  if (roles.some((r) => ADMIN.includes(r))) return "admin";
  if (roles.includes("faculty") || roles.includes("hod")) return "teacher";
  if (roles.includes("guardian")) return "guardian";
  if (roles.includes("student")) return "student";
  if (roles.includes("driver")) return "driver";
  return "staff";
}

export type Tile = { key: string; label: string; feature: string; permission?: string; personas: Persona[] };

export const TILES: Tile[] = [
  { key: "attendance", label: "Take attendance", feature: "academics.attendance", permission: "academics.attendance.create", personas: ["teacher", "admin"] },
  { key: "timetable", label: "My timetable", feature: "academics.timetable", personas: ["teacher", "student"] },
  { key: "children", label: "My children", feature: "student.master", personas: ["guardian"] },
  { key: "mystudies", label: "My attendance and marks", feature: "student.master", personas: ["student"] },
  { key: "driver", label: "My trips", feature: "campus.transport", permission: "campus.transport.operate", personas: ["driver"] },
  { key: "fees", label: "Fees", feature: "finance.fees", permission: "finance.invoice.read", personas: ["guardian", "student"] },
  { key: "transport", label: "Bus status", feature: "campus.transport", permission: "campus.transport.read", personas: ["guardian", "student"] },
  { key: "notices", label: "Messages", feature: "connect.email", permission: "connect.preference.read", personas: ["teacher", "guardian", "student", "driver", "staff", "admin"] },
];
