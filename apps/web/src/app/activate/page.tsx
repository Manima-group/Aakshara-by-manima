import { Suspense } from "react";
import { ActivateFlow } from "./ActivateFlow";

export const metadata = { title: "Activate your parent account" };

export default function ActivatePage() {
  return (
    <main id="main" className="auth-wrap">
      <Suspense fallback={<p role="status">Loading…</p>}>
        <ActivateFlow />
      </Suspense>
    </main>
  );
}
