"use client";

import Link from "next/link";
import { PageHead } from "@/design/components";
import { ApiErrorView, DeniedState, EmptyState, LoadingState } from "@/design/states";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Course = { id: string; code: string; title: string; role: string; description: string | null };
type Resume = { completed_lessons: number; total_lessons: number };

/** Student's own courses (published courses they are enrolled in). */
function MyCourses() {
  const list = useApi<Course[]>("/lms/courses");
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  const mine = (list.data ?? []).filter((c) => c.role === "learner");
  if (!mine.length) return <EmptyState title="No courses yet">Your teachers publish courses for your class here.</EmptyState>;
  return <ul className="card-list">{mine.map((c) => <CourseCard key={c.id} c={c} />)}</ul>;
}

function CourseCard({ c }: { c: Course }) {
  const r = useApi<Resume>(`/lms/courses/${c.id}/resume`);
  const pct = r.data && r.data.total_lessons ? Math.round((r.data.completed_lessons * 100) / r.data.total_lessons) : 0;
  return (
    <li className="card stack">
      <h2 className="h3"><Link href={`/parent/learn/${c.id}`}>{c.title}</Link></h2>
      <span className="meta">{c.code}</span>
      {r.data && (
        <>
          <div className="progress" role="progressbar" aria-label={`${c.title} progress`} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${pct}%` }} /></div>
          <span className="meta">{r.data.completed_lessons} of {r.data.total_lessons} lessons done</span>
        </>
      )}
    </li>
  );
}

export default function Page() {
  const { caps, me } = useSession();
  const on = caps?.features["lms.core"]?.state === "enabled" && !!caps?.permissions.includes("lms.course.read") && me.roles.includes("student");
  return (
    <>
      <PageHead title="My courses" crumbs={[{ href: "/parent", label: "My records" }, { label: "My courses" }]}>
        <p className="muted">Lessons, assignments and quizzes from your teachers. Your place is saved, so you can carry on where you stopped on any device.</p>
      </PageHead>
      {caps && !on ? <DeniedState /> : caps ? <MyCourses /> : null}
    </>
  );
}
