import AsyncStorage from "@react-native-async-storage/async-storage";
import NetInfo from "@react-native-community/netinfo";
import { api } from "../api/client";

/**
 * Offline attendance queue (V4 academics offline mode). Marks are queued with a unique op_id and the record version
 * the teacher saw; replay goes to POST /academics/attendance/sync which is idempotent per op_id and reports stale
 * versions as conflicts instead of overwriting. Only ids + status are stored (no names); cleared on sign-out.
 */
export type AttendanceStatus = "present" | "absent" | "late" | "excused" | "leave";
export type SyncOp = { op_id: string; section_id: string; on_date: string; period: number; student_id: string; status: AttendanceStatus; base_version: number };
export type SyncResult = { op_id: string; result: "applied" | "duplicate" | "conflict" | "rejected"; reason?: string; server_version?: number; server_status?: string | null };

const KEY = "aakshara.attendance.queue.v1";

const newOpId = () => `att-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

export async function pending(): Promise<SyncOp[]> {
  const raw = await AsyncStorage.getItem(KEY);
  return raw ? (JSON.parse(raw) as SyncOp[]) : [];
}

export async function enqueue(op: Omit<SyncOp, "op_id">): Promise<SyncOp> {
  const q = await pending();
  // Last mark for the same student/session wins locally; the earlier op is dropped before it is sent.
  const rest = q.filter((x) => !(x.section_id === op.section_id && x.on_date === op.on_date && x.period === op.period && x.student_id === op.student_id));
  const full = { ...op, op_id: newOpId() };
  await AsyncStorage.setItem(KEY, JSON.stringify([...rest, full]));
  return full;
}

/** Replays the queue in batches of 200. Every op the server answered leaves the queue; conflicts/rejections are returned for teacher review (never retried blindly). */
export async function flush(): Promise<{ sent: number; conflicts: SyncResult[] }> {
  const net = await NetInfo.fetch();
  if (!net.isConnected) return { sent: 0, conflicts: [] };
  let q = await pending();
  const conflicts: SyncResult[] = [];
  let sent = 0;
  while (q.length) {
    const batch = q.slice(0, 200);
    const out = await api<{ results: SyncResult[] }>("/academics/attendance/sync", { body: { ops: batch } });
    const done = new Set(out.results.map((r) => r.op_id));
    conflicts.push(...out.results.filter((r) => r.result === "conflict" || r.result === "rejected"));
    sent += batch.length;
    q = q.filter((x) => !done.has(x.op_id));
    await AsyncStorage.setItem(KEY, JSON.stringify(q));
    if (batch.every((b) => !done.has(b.op_id))) break; // server returned nothing usable; stop to avoid a loop
  }
  return { sent, conflicts };
}

export const clearQueue = () => AsyncStorage.removeItem(KEY);
