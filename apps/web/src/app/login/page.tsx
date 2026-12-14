import { Suspense } from "react";
import { LoginFlow } from "./LoginFlow";

export const metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <main id="main" className="auth-wrap">
      <Suspense fallback={<p role="status">Loading…</p>}>
        <LoginFlow />
      </Suspense>
    </main>
  );
}
