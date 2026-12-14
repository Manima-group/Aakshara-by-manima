import { ProductPage } from "@/components/public/ProductPage";
import { PATHASHALA } from "@/components/public/SiteChrome";

export const metadata = { title: "Aakshara Pathashala — School Management System" };

export default function Pathashala() {
  return (
    <ProductPage
      edition="school"
      name={PATHASHALA}
      tagline="Everything a school runs on — from the first enquiry to the final report card — with parents kept informed and fees reconciled."
      modules={[
        { title: "Admissions", body: "Enquiries, online applications, seat matrix and offers that convert to a single student record." },
        { title: "Students & guardians", body: "Multiple guardians, siblings, authorised pickup and consent, with history preserved." },
        { title: "Attendance & timetable", body: "Daily or period-wise attendance, conflict-checked timetables and substitutions." },
        { title: "Examinations", body: "Marks entry, moderation, scheduled publication and report cards that never change silently." },
        { title: "Aakshara Learn", body: "Courses, assignments, quizzes and progress for students, with summaries for parents." },
        { title: "Fees & receipts", body: "Fee plans, instalments, counter and online collection, and branded receipts by WhatsApp or print." },
        { title: "Transport & campus", body: "Routes, boarding, visitors, library, clinic and stores." },
        { title: "Studios", body: "Forms, workflows, documents, reports and your school website — configured, not coded." },
      ]}
    />
  );
}
