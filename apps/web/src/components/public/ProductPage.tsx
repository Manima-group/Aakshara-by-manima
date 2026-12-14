import { DemoForm } from "./DemoForm";
import { PublicPage } from "./SiteChrome";

type Props = { edition: "school" | "college"; name: string; tagline: string; modules: { title: string; body: string }[] };

export function ProductPage({ edition, name, tagline, modules }: Props) {
  return (
    <PublicPage>
      <section className="band band-tint" aria-labelledby="p-title">
        <div className="wrap">
          <p className="eyebrow">{edition === "school" ? "School edition" : "College edition"}</p>
          <h1 id="p-title" className="hero-title" style={{ maxWidth: "24ch" }}>{name}</h1>
          <p className="lead">{tagline}</p>
          <div className="btn-row" style={{ marginTop: 20 }}>
            <a className="btn btn-primary" href="#demo">Request a demo</a>
            <a className="btn btn-ghost" href="/login">Sign in</a>
          </div>
        </div>
      </section>
      <section className="band" aria-labelledby="modules">
        <div className="wrap">
          <p className="eyebrow">What’s included</p>
          <h2 id="modules" className="serif" style={{ fontSize: 30 }}>Modules you can switch on as you grow</h2>
          <ul className="feature-list">
            {modules.map((m) => (
              <li key={m.title}><h3>{m.title}</h3><p>{m.body}</p></li>
            ))}
          </ul>
          <p className="meta">Optional modules are enabled per institution by Manima. External services such as payment gateways and messaging go live only after provider approval.</p>
        </div>
      </section>
      <section className="band band-tint" id="demo" aria-labelledby="demo-title">
        <div className="wrap" style={{ maxWidth: 760 }}>
          <p className="eyebrow">Book a walkthrough</p>
          <h2 id="demo-title" className="serif" style={{ fontSize: 30 }}>Request a demo</h2>
          <div className="card">
            <DemoForm edition={edition} />
          </div>
        </div>
      </section>
    </PublicPage>
  );
}
