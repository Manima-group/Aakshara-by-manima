import { ProductPage } from "@/components/public/ProductPage";
import { KALASHALA } from "@/components/public/SiteChrome";

export const metadata = { title: "Aakshara Kalashala — College Management System" };

export default function Kalashala() {
  return (
    <ProductPage
      edition="college"
      name={KALASHALA}
      tagline="Programs, semesters and credits, examinations and results, placements and accreditation evidence — for junior, degree and professional colleges."
      modules={[
        { title: "Departments & programs", body: "Versioned schemes per cohort, electives, prerequisites and course registration." },
        { title: "Examinations & results", body: "Internal and external assessment, SGPA/CGPA, revaluation and transcripts with full history." },
        { title: "Outcome-based education", body: "Program and course outcomes, attainment calculations and IQAC evidence." },
        { title: "Aakshara Learn", body: "Course content, assignments and quizzes with adult learner privacy built in." },
        { title: "Placements & career", body: "Employer drives, consent-based profiles, internships and alumni." },
        { title: "Fees & accounts", body: "Semester fees, instalments, verified receipts, ledgers and reconciliation." },
        { title: "Hostel & library", body: "Rooms, beds, mess, catalogue and loans without double allocation." },
        { title: "Research", body: "Projects, grants, milestones and ethics approvals with restricted access." },
      ]}
    />
  );
}
