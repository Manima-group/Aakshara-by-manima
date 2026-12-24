import { useState } from "react";
import { Pressable, Text, View } from "react-native";
import { api } from "../api/client";
import { useApi } from "../api/useApi";
import { colors } from "../theme";
import { Button, Card, Empty, ErrorText, H1, H2, k, Loading, Meta, Screen } from "../ui/kit";

type Child = { id: string; admission_no: string; full_name: string; status: string };
type Att = { percentage: number | null; days: number; absences: string[] };
type Diary = { id: string; kind: string; title: string; body: string | null; due_date: string | null; requires_ack: boolean; acknowledged: boolean };
type Res = { session_id: string; session: string; pct: string | null; sgpa: string | null; passed: boolean };

/** Guardian and student home on the phone: one child at a time, attendance, homework (with acknowledgement) and results. */
export function ChildrenScreen({ canAttendance, canDiary, canResults }: { canAttendance: boolean; canDiary: boolean; canResults: boolean }) {
  const kids = useApi<Child[]>("/students/mine");
  const [sel, setSel] = useState<string | null>(null);
  if (kids.loading) return <Loading />;
  if (kids.error) return <Screen><ErrorText error={kids.error} onRetry={kids.reload} /></Screen>;
  const list = kids.data ?? [];
  const child = list.find((c) => c.id === sel) ?? list[0];
  if (!child) return <Screen><Empty title="No linked records yet">Ask the school office to verify your guardian link.</Empty></Screen>;
  return (
    <Screen>
      {list.length > 1 && (
        <View style={k.row} accessibilityRole="tablist">
          {list.map((c) => (
            <Pressable key={c.id} accessibilityRole="tab" accessibilityState={{ selected: c.id === child.id }} onPress={() => setSel(c.id)}
              style={{ minHeight: 44, paddingHorizontal: 14, borderRadius: 999, justifyContent: "center", borderWidth: 1, borderColor: colors.navy, backgroundColor: c.id === child.id ? colors.navy : colors.white }}>
              <Text style={{ color: c.id === child.id ? colors.white : colors.navy }}>{c.full_name.split(" ")[0]}</Text>
            </Pressable>
          ))}
        </View>
      )}
      <H1>{child.full_name}</H1>
      <Meta>Admission no. {child.admission_no}</Meta>
      {canAttendance && <Attendance id={child.id} />}
      {canDiary && <Homework studentId={child.id} />}
      {canResults && <Results id={child.id} />}
    </Screen>
  );
}

function Attendance({ id }: { id: string }) {
  const a = useApi<Att>(`/academics/attendance/students/${id}`);
  return (
    <Card>
      <H2>Attendance</H2>
      {a.loading ? <Loading /> : a.error ? <ErrorText error={a.error} onRetry={a.reload} /> : a.data && (
        <>
          <Text style={{ fontSize: 28, fontWeight: "700", color: colors.navy }}>{a.data.percentage != null ? `${a.data.percentage}%` : "—"}</Text>
          <Meta>{a.data.days} school days recorded{a.data.absences.length ? ` · absent on ${a.data.absences.slice(0, 5).join(", ")}` : ""}</Meta>
        </>
      )}
    </Card>
  );
}

function Homework({ studentId }: { studentId: string }) {
  const r = useApi<Diary[]>("/academics/diary");
  const [err, setErr] = useState<unknown>(null);
  async function ack(id: string) {
    setErr(null);
    try { await api(`/academics/diary/${id}/ack`, { body: { student_id: studentId } }); await r.reload(); } catch (e) { setErr(e); }
  }
  return (
    <Card>
      <H2>Homework and notes</H2>
      {err ? <ErrorText error={err} /> : null}
      {r.loading ? <Loading /> : r.error ? <ErrorText error={r.error} onRetry={r.reload} /> : !r.data?.length ? <Meta>Nothing from teachers yet.</Meta> : r.data.slice(0, 10).map((e) => (
        <View key={e.id} style={{ gap: 4, paddingVertical: 6 }}>
          <Text style={{ fontWeight: "700", color: colors.navy }}>{e.title}{e.due_date ? <Text style={{ fontWeight: "400", color: colors.muted }}> · due {e.due_date}</Text> : null}</Text>
          {e.body ? <Text>{e.body}</Text> : null}
          {e.requires_ack && (e.acknowledged ? <Meta>You acknowledged this.</Meta> : <Button label="I have read this" onPress={() => ack(e.id)} />)}
        </View>
      ))}
    </Card>
  );
}

function Results({ id }: { id: string }) {
  const r = useApi<Res[]>(`/exams/students/${id}/results`);
  return (
    <Card>
      <H2>Results</H2>
      {r.loading ? <Loading /> : r.error ? <ErrorText error={r.error} onRetry={r.reload} /> : !r.data?.length ? <Meta>No results published yet.</Meta> : r.data.map((x) => (
        <Text key={x.session_id}>{x.session}: {x.pct != null ? `${x.pct}%` : ""}{x.sgpa ? ` · GPA ${x.sgpa}` : ""} · {x.passed ? "Passed" : "To clear"}</Text>
      ))}
    </Card>
  );
}
