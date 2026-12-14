import type { ReactNode } from "react";
import { ApiError } from "@/lib/api";

export function LoadingState({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="state" role="status" aria-live="polite">
      <p>{label}</p>
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state">
      <h2>{title}</h2>
      {children}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const e = error instanceof ApiError ? error : null;
  const notBuilt = e?.status === 404 && (e.code === "not_found" || e.code === "http_404");
  return (
    <div className="state state-error" role="alert">
      <h2>{notBuilt ? "Not available in this build" : "Something went wrong"}</h2>
      <p>
        {notBuilt
          ? "This workspace's service is not part of the running build yet. No data is shown rather than placeholder values."
          : e?.message ?? "The request could not be completed."}
      </p>
      {e?.requestId && (
        <p className="meta">
          Reference: <code>{e.requestId}</code>
        </p>
      )}
      {onRetry && (
        <button type="button" className="btn btn-ghost btn-sm" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}

export function DeniedState({ title = "Not enabled for your institution", detail }: { title?: string; detail?: string }) {
  return (
    <div className="state state-denied" role="alert">
      <h2>{title}</h2>
      <p>{detail ?? "This module is not part of your institution's current plan or your role does not include it."}</p>
      <p className="meta">Institution administrators can request access from Settings → Modules & features. Manima approves changes.</p>
    </div>
  );
}

export function ProviderUnavailableState({ provider }: { provider: string }) {
  return (
    <div className="state state-denied" role="alert">
      <h2>Provider not ready</h2>
      <p>
        The {provider} provider is not configured for live use. Actions that need it are disabled; records and history remain available.
      </p>
    </div>
  );
}

/** Choose the right state for an API error. */
export function ApiErrorView({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  if (error instanceof ApiError) {
    if (error.code === "feature_not_enabled" || error.code === "feature_unknown") {
      const d = error.details as { feature?: string; state?: string; reason?: string } | undefined;
      return <DeniedState detail={d?.feature ? `${d.feature} is ${d.state?.replace(/_/g, " ")} (${d.reason}).` : undefined} />;
    }
    if (error.code === "permission_denied") return <DeniedState title="Not permitted" detail="Your role does not allow this action." />;
    if (error.code === "provider_not_ready" || error.code === "provider_unavailable") return <ProviderUnavailableState provider="external" />;
  }
  return <ErrorState error={error} onRetry={onRetry} />;
}
