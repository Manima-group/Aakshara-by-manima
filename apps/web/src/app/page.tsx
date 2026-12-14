import Link from "next/link";
import { KALASHALA, PATHASHALA, PublicPage } from "@/components/public/SiteChrome";

export default function Home() {
  return (
    <PublicPage>
      <section className="band band-tint" aria-labelledby="hero-title">
        <div className="wrap">
          <p className="eyebrow">Education management, one platform</p>
          <h1 id="hero-title" className="hero-title">One institution. One platform. Complete control.</h1>
          <p className="lead">
            Admissions, academics, learning, fees and receipts, people and campus operations — configured for your
            institution on a shared, secure Aakshara platform operated by Manima.
          </p>
          <h2 className="serif" style={{ marginTop: 32, fontSize: 24 }}>Choose your edition</h2>
          <div className="edition-grid" role="list">
            <article className="edition-card" role="listitem" aria-labelledby="ed-school">
              <p className="eyebrow">For schools · Pre-primary to Class 12</p>
              <h2 id="ed-school">{PATHASHALA}</h2>
              <p>Classes and sections, guardians, daily attendance, report cards, fee collection with branded receipts, transport and a complete learning space.</p>
              <div className="btn-row">
                <Link className="btn btn-primary" href="/pathashala">Explore Pathashala</Link>
                <Link className="btn btn-ghost" href="/pathashala#demo">Request a demo</Link>
              </div>
            </article>
            <article className="edition-card" role="listitem" aria-labelledby="ed-college">
              <p className="eyebrow">For colleges · Junior, degree and professional</p>
              <h2 id="ed-college">{KALASHALA}</h2>
              <p>Departments and programs, semesters and credits, examinations with SGPA/CGPA, outcome-based education, placements and research.</p>
              <div className="btn-row">
                <Link className="btn btn-primary" href="/kalashala">Explore Kalashala</Link>
                <Link className="btn btn-ghost" href="/kalashala#demo">Request a demo</Link>
              </div>
            </article>
          </div>
        </div>
      </section>
      <section className="band" aria-labelledby="why">
        <div className="wrap">
          <p className="eyebrow">Built for trust</p>
          <h2 id="why" className="serif" style={{ fontSize: 30 }}>Your institution’s records stay yours</h2>
          <ul className="feature-list">
            <li><h3>Strict separation</h3><p>Each institution’s data is isolated at the database level, and every request is checked against your role and plan.</p></li>
            <li><h3>Verified money</h3><p>Receipts are issued only for verified collections, with numbering and history that cannot be silently changed.</p></li>
            <li><h3>Configured, not forked</h3><p>Forms, workflows, documents and reports adapt to your rules without custom code.</p></li>
            <li><h3>Move in safely</h3><p>The Migration Centre rehearses your import with dry runs and reconciled balances before go-live.</p></li>
          </ul>
        </div>
      </section>
    </PublicPage>
  );
}
