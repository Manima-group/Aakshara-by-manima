import { useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import { enqueue, flush, type AttendanceStatus, type SyncResult } from "../offline/attendanceQueue";
import { colors, radius, touch } from "../theme";

const STATUSES: AttendanceStatus[] = ["present", "absent", "late", "excused", "leave"];

/**
 * Offline-first attendance capture. The roster comes from the section API when online; marks are always queued
 * locally first and synced with POST /academics/attendance/sync. Conflicts are shown, never silently overwritten.
 */
export function AttendanceScreen({ onQueued }: { onQueued: () => void }) {
  const [sectionId, setSectionId] = useState("");
  const [studentId, setStudentId] = useState("");
  const [status, setStatus] = useState<AttendanceStatus>("present");
  const [msg, setMsg] = useState<string | null>(null);
  const [conflicts, setConflicts] = useState<SyncResult[]>([]);
  const today = new Date().toISOString().slice(0, 10);

  async function mark() {
    await enqueue({ section_id: sectionId, student_id: studentId, on_date: today, period: 0, status, base_version: 0 });
    setMsg("Saved on this device. It will sync when you are online."); onQueued();
  }
  async function sync() {
    try { const r = await flush(); setConflicts(r.conflicts); setMsg(`Sent ${r.sent} mark(s).`); onQueued(); }
    catch { setMsg("Sync failed. Your marks are still saved on this device."); }
  }
  return (
    <View style={s.wrap}>
      <Text accessibilityRole="header" style={s.h1}>Attendance · {today}</Text>
      <Text style={s.label} nativeID="sec-l">Section</Text>
      <TextInput accessibilityLabelledBy="sec-l" style={s.input} value={sectionId} onChangeText={setSectionId} autoCapitalize="none" />
      <Text style={s.label} nativeID="stu-l">Student</Text>
      <TextInput accessibilityLabelledBy="stu-l" style={s.input} value={studentId} onChangeText={setStudentId} autoCapitalize="none" />
      <View style={s.row} accessibilityRole="radiogroup">
        {STATUSES.map((x) => (
          <Pressable key={x} accessibilityRole="radio" accessibilityState={{ checked: status === x }} style={[s.chip, status === x && s.chipOn]} onPress={() => setStatus(x)}>
            <Text style={[s.chipText, status === x && s.chipTextOn]}>{x}</Text>
          </Pressable>
        ))}
      </View>
      <Pressable accessibilityRole="button" style={s.cta} disabled={!sectionId || !studentId} onPress={mark}><Text style={s.ctaText}>Save mark</Text></Pressable>
      <Pressable accessibilityRole="button" style={s.secondary} onPress={sync}><Text style={s.secondaryText}>Sync now</Text></Pressable>
      {msg && <Text accessibilityLiveRegion="polite" style={s.meta}>{msg}</Text>}
      {conflicts.map((c) => <Text key={c.op_id} style={s.conflict}>Needs review: {c.result}{c.reason ? ` (${c.reason})` : ""}{c.server_status ? `, server has ${c.server_status}` : ""}</Text>)}
    </View>
  );
}

const s = StyleSheet.create({
  wrap: { flex: 1, padding: 20, gap: 8, backgroundColor: colors.white },
  h1: { fontSize: 22, fontWeight: "700", color: colors.navy, marginBottom: 8 },
  label: { color: colors.navy, fontWeight: "600" },
  input: { minHeight: touch, borderWidth: 1, borderColor: "#C9D4EA", borderRadius: radius.sm, paddingHorizontal: 12 },
  row: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginVertical: 8 },
  chip: { minHeight: touch, paddingHorizontal: 14, borderRadius: 999, borderWidth: 1, borderColor: colors.navy, justifyContent: "center" },
  chipOn: { backgroundColor: colors.navy },
  chipText: { color: colors.navy, textTransform: "capitalize" },
  chipTextOn: { color: colors.white },
  cta: { minHeight: touch, borderRadius: radius.md, backgroundColor: colors.yellow, alignItems: "center", justifyContent: "center" },
  ctaText: { color: colors.navy, fontWeight: "700" },
  secondary: { minHeight: touch, borderRadius: radius.md, borderWidth: 1, borderColor: colors.blue, alignItems: "center", justifyContent: "center" },
  secondaryText: { color: colors.blue, fontWeight: "600" },
  meta: { color: colors.muted },
  conflict: { color: colors.danger },
});
