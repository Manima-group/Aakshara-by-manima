import Link from "next/link";
import type { ReactNode } from "react";

export const PATHASHALA = "Aakshara Pathashala by Manima — School Management System";
export const KALASHALA = "Aakshara Kalashala by Manima — College Management System";

export function SiteHeader() {
  return (
    <header className="site-nav">
      <div className="site-nav-in">
        <Link href="/" className="brand" aria-label="Aakshara by Manima home">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/icons/aakshara.svg" alt="" width={40} height={40} />
          <span>
            Aakshara
            <span className="brand-sub">by Manima</span>
          </span>
        </Link>
        <nav aria-label="Main" className="site-links">
          <Link href="/pathashala">Schools</Link>
          <Link href="/kalashala">Colleges</Link>
          <Link href="/login">Sign in</Link>
        </nav>
      </div>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="site-footer">
      <div className="wrap">
        <p><strong>Aakshara by Manima</strong> · Manima AI-Tech Solutions</p>
        <p className="meta" style={{ color: "#c6d2f5" }}>
          One shared, multi-tenant platform for schools and colleges. Demo environments use fictional data only.
        </p>
        <p><Link href="/pathashala">Pathashala for schools</Link> · <Link href="/kalashala">Kalashala for colleges</Link> · <Link href="/login">Sign in</Link></p>
      </div>
    </footer>
  );
}

export function PublicPage({ children }: { children: ReactNode }) {
  return (
    <>
      <SiteHeader />
      <main id="main">{children}</main>
      <SiteFooter />
    </>
  );
}
