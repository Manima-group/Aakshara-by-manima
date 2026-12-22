"use client";

import Link from "next/link";
import { StatusBadge } from "@/design/components";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Period = { slot_id: string; period: number; duration: number; section_id: string; section: string | null; subject: string | null; register_taken: boolean };
type Sec = { id: string; name: string; class_teacher: boolean; students: number; register_taken: boolean; absent: number };
type Day = {
  on_date: string; weekday: string; timetable_version: number | null; periods: Period[]; sections: Sec[];
  registers_pending: number; leave_to_review: number; my_corrections_pending: number;
  recent_homework: { id: string; section: string | null; kind: string; title: string; due_date: string | null }[];
};
type MarksDue = { session_id: string; session: string; subject: string | null; subject_code: string | null };

/** Teacher's daily dashboard: what to do today, each item linking to the screen that does it. */
export function TeacherDay() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const day = useApi<Day>(can("academics.attendance.create") ? "/academics/my-day" : null);
  const marks = useApi<MarksDue[]>(can("exams.marks.enter") ? "/exams/marks/assignments" : null);
  const d = day.data;
  if (!d || (!d.sections.length && !d.periods.length)) return null;
  const todo = [
    d.registers_pending > 0 && { label: `${d.registers_pending} class register${d.registers_pending > 1 ? "s" : ""} to mark`, href: "/app/attendance" },
    d.leave_to_review > 0 && { label: `${d.leave_to_review} leave request${d.leave_to_review > 1 ? "s" : ""} to review`, href: "/app/attendance?tab=leave" },
    (marks.data?.length ?? 0) > 0 && { label: `Marks open for ${marks.data!.length} paper${marks.data!.length > 1 ? "s" : ""}`, href: "/app/exams" },
    d.my_corrections_pending > 0 && { label: `${d.my_corrections_pending} of your attendance corrections awaiting approval`, href: "" },
  ].filter(Boolean) as { label: string; href: string }[];
  return (
    <section aria-labelledby="myday-h" className="card" style={{ marginBottom: 24 }}>
      <h2 id="myday-h" className="h3">My day · {d.weekday}</h2>
      {todo.length ? (
        <ul className="todo-list">
          {todo.map((t) => <li key={t.label}>{t.href ? <Link href={t.href}>{t.label}</Link> : t.label}</li>)}
        </ul>
      ) : <p className="muted">Nothing waiting on you right now.</p>}
      <div className="grid-2">
        <div>
          <h3 className="h4">Today&apos;s periods</h3>
          {d.periods.length ? (
            <table className="table">
              <thead><tr><th scope="col">Period</th><th scope="col">Class</th><th scope="col">Subject</th><th scope="col">Class register</th></tr></thead>
              <tbody>{d.periods.map((p) => (
                <tr key={p.slot_id}>
                  <td>{p.period}</td><td>{p.section}</td><td>{p.subject}</td>
                  <td>{p.register_taken ? <StatusBadge status="taken" /> : <Link href={`/app/attendance?section=${p.section_id}`}>Open register</Link>}</td>
                </tr>))}
              </tbody>
            </table>
          ) : <p className="small muted">{d.timetable_version ? "No periods scheduled for you today." : "No published timetable yet."}</p>}
        </div>
        <div>
          <h3 className="h4">My classes</h3>
          <table className="table">
            <thead><tr><th scope="col">Class</th><th scope="col">Students</th><th scope="col">Today&apos;s register</th></tr></thead>
            <tbody>{d.sections.map((s) => (
              <tr key={s.id}>
                <td>{s.name}{s.class_teacher && <span className="small muted"> · class teacher</span>}</td>
                <td>{s.students}</td>
                <td>{s.register_taken
                  ? <>{s.absent ? `${s.absent} absent` : "All present"}</>
                  : s.class_teacher ? <Link href={`/app/attendance?section=${s.id}`}>Mark register</Link> : <span className="muted">Not yet</span>}</td>
              </tr>))}
            </tbody>
          </table>
        </div>
      </div>
      {marks.data && marks.data.length > 0 && (
        <>
          <h3 className="h4">Marks to enter</h3>
          <ul>{marks.data.map((m) => <li key={m.session_id + m.subject_code}><Link href={`/app/exams/${m.session_id}`}>{m.session}: {m.subject}</Link></li>)}</ul>
        </>
      )}
      {d.recent_homework.length > 0 && (
        <>
          <h3 className="h4">Homework and notes you posted</h3>
          <ul>{d.recent_homework.map((h) => <li key={h.id}>{h.section}: {h.title}{h.due_date ? <span className="small muted"> · due {h.due_date}</span> : null}</li>)}</ul>
        </>
      )}
    </section>
  );
}
