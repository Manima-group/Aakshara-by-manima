import Link from "next/link";

export const metadata = { title: "Offline" };
export default function Offline() {
  return (
    <main id="main" className="auth-wrap">
      <div className="auth-card">
        <h1>You are offline</h1>
        <p>Aakshara needs a connection to load institution data. Nothing private is stored on this device by the web app. Reconnect and try again.</p>
        <Link className="btn btn-primary" href="/app">Retry</Link>
      </div>
    </main>
  );
}
