"use client";

import { use, useEffect, useState } from "react";
import { PublicPage } from "@/components/public/SiteChrome";
import { ApiError, api } from "@/lib/api";

type Site = { name?: string; institution_name?: string; admissions_open?: boolean; pages?: unknown[] };

export default function Apply({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  const [state, setState] = useState<"loading" | "closed" | "open">("loading");
  const [site, setSite] = useState<Site | null>(null);
  useEffect(() => {
    api<Site>(`/public/sites/${encodeURIComponent(slug)}`)
      .then((s) => { setSite(s); setState(s.admissions_open ? "open" : "closed"); })
      .catch((e) => { if (!(e instanceof ApiError)) console.error(e); setState("closed"); });
  }, [slug]);
  return (
    <PublicPage>
      <section className="band band-tint">
        <div className="wrap" style={{ maxWidth: 720 }}>
          <p className="eyebrow">Admissions</p>
          <h1 className="serif" style={{ fontSize: 34 }}>{site?.institution_name ?? site?.name ?? "Online application"}</h1>
          <div className="card" aria-live="polite">
            {state === "loading" && <p role="status">Loading admission details…</p>}
            {state === "closed" && (
              <>
                <h2>Applications open soon</h2>
                <p>This institution is not accepting online applications through Aakshara right now. Please contact the admissions office.</p>
              </>
            )}
            {state === "open" && (
              <>
                <h2>Applications are open</h2>
                <p>Start your application. You can save a draft and resume later using the secure link we provide.</p>
                <p className="meta">The application form is served by the admissions service for this institution.</p>
              </>
            )}
          </div>
        </div>
      </section>
    </PublicPage>
  );
}
