"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { formatDate, formatDateTime, humanize } from "@/lib/format";
import { MoneyText, StatusBadge } from "./components";
import { ApiErrorView, EmptyState, LoadingState } from "./states";

export type TableColumn<T> = {
  key: string;
  label: string;
  kind?: "money" | "date" | "status" | "text";
  sortable?: boolean; // only allowlisted server sort keys
  render?: (row: T) => ReactNode;
};

type Props<T> = {
  endpoint: string;
  columns: TableColumn<T>[];
  query?: Record<string, string | undefined>;
  caption: string;
  searchable?: boolean;
  defaultSort?: string;
  rowKey?: (row: T) => string;
  exportName?: string;
  emptyTitle?: string;
  reloadKey?: number;
  initialSearch?: string;
};

type PageShape<T> = { items: T[]; next_cursor: string | null; total: number; total_capped?: boolean; scope?: string };

function cell(row: Record<string, unknown>, c: TableColumn<Record<string, unknown>>): ReactNode {
  const v = row[c.key];
  if (c.render) return c.render(row);
  if (v === null || v === undefined || v === "") return "—";
  if (c.kind === "money") return <MoneyText minor={Number(v)} />;
  if (c.kind === "date") return /^\d{4}-\d{2}-\d{2}$/.test(String(v)) ? formatDate(`${String(v)}T00:00:00`) : formatDateTime(String(v));
  if (c.kind === "status") return <StatusBadge status={String(v)} />;
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

function toCsv(columns: { key: string; label: string }[], rows: Record<string, unknown>[]): string {
  // CSV/formula injection protection mirrors the API's csv_safe().
  const safe = (v: unknown) => {
    let s = v === null || v === undefined ? "" : typeof v === "object" ? JSON.stringify(v) : String(v);
    if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
    return `"${s.replace(/"/g, '""')}"`;
  };
  return [columns.map((c) => safe(c.label)).join(","), ...rows.map((r) => columns.map((c) => safe(r[c.key])).join(","))].join("\n");
}

/** Server-driven table: filters, allowlisted sort, cursor pagination, record count + scope, column visibility, export. */
export function DataTable<T extends Record<string, unknown>>({
  endpoint, columns, query, caption, searchable, defaultSort, rowKey, exportName, emptyTitle, reloadKey, initialSearch,
}: Props<T>) {
  const [rows, setRows] = useState<T[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [capped, setCapped] = useState(false);
  const [scope, setScope] = useState<string | undefined>();
  const [cursor, setCursor] = useState<string | null>(null);
  const [stack, setStack] = useState<(string | null)[]>([]);
  const [next, setNext] = useState<string | null>(null);
  const [q, setQ] = useState(initialSearch ?? "");
  const [qApplied, setQApplied] = useState(initialSearch ?? "");
  const [sort, setSort] = useState<string | undefined>(defaultSort);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const queryKey = JSON.stringify(query ?? {});
  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api<PageShape<T> | T[]>(endpoint, { query: { limit: 25, ...(JSON.parse(queryKey) as Record<string, string | undefined>), q: qApplied || undefined, cursor: cursor ?? undefined, sort } });
      if (Array.isArray(res)) {
        setRows(res); setTotal(res.length); setNext(null); setScope(undefined);
      } else if (res && Array.isArray((res as PageShape<T>).items)) {
        setRows(res.items); setTotal(res.total ?? res.items.length); setCapped(!!res.total_capped); setNext(res.next_cursor ?? null); setScope(res.scope);
      } else {
        // Non-paged envelopes (e.g. {"version": 3, "slots": [...]}) — render the first array property.
        const arr = Object.values((res ?? {}) as Record<string, unknown>).find(Array.isArray) as T[] | undefined;
        setRows(arr ?? []); setTotal(arr?.length ?? 0); setNext(null); setScope(undefined);
      }
    } catch (e) {
      setError(e);
    } finally {
      setLoading(false);
    }
    // reloadKey is an explicit refetch trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [endpoint, queryKey, qApplied, cursor, sort, reloadKey]);

  useEffect(() => {
    // Data fetch on parameter change: loading state is set before the request by design.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    load();
  }, [load]);

  const visible = columns.filter((c) => !hidden.has(c.key));

  const exportCsv = () => {
    const blob = new Blob([toCsv(visible, rows)], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${exportName ?? "export"}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <section aria-label={caption}>
      <div className="toolbar">
        {searchable && (
          <form
            className="btn-row"
            role="search"
            onSubmit={(e) => {
              e.preventDefault();
              setCursor(null); setStack([]); setQApplied(q.trim());
            }}
          >
            <div className="field">
              <label htmlFor={`search-${caption}`} className="sr-only">Search {caption}</label>
              <input id={`search-${caption}`} className="input" placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} maxLength={80} />
            </div>
            <button className="btn btn-secondary btn-sm" type="submit">Search</button>
          </form>
        )}
        <details>
          <summary className="btn btn-ghost btn-sm">Columns</summary>
          <fieldset style={{ border: 0, padding: 8 }}>
            <legend className="sr-only">Visible columns</legend>
            {columns.map((c) => (
              <label key={c.key} className="check">
                <input type="checkbox" checked={!hidden.has(c.key)} onChange={() => {
                  const h = new Set(hidden);
                  if (h.has(c.key)) h.delete(c.key); else h.add(c.key);
                  setHidden(h);
                }} />
                {c.label}
              </label>
            ))}
          </fieldset>
        </details>
        <button type="button" className="btn btn-ghost btn-sm" onClick={exportCsv} disabled={!rows.length}>Export page (CSV)</button>
        <span className="meta" aria-live="polite">
          {total !== null ? `${total.toLocaleString("en-IN")}${capped ? "+" : ""} record${total === 1 && !capped ? "" : "s"}` : ""}
          {qApplied ? ` · filter "${qApplied}"` : ""}
          {scope ? ` · ${scope}` : ""}
        </span>
      </div>
      {loading && <LoadingState />}
      {!loading && !!error && <ApiErrorView error={error} onRetry={load} />}
      {!loading && !error && rows.length === 0 && <EmptyState title={emptyTitle ?? "No records yet"} />}
      {!loading && !error && rows.length > 0 && (
        <div className="table-wrap" tabIndex={0}>
          <table className="data">
            <caption className="sr-only">{caption}</caption>
            <thead>
              <tr>
                {visible.map((c) => {
                  const dir = sort === c.key ? "ascending" : sort === `-${c.key}` ? "descending" : undefined;
                  return (
                    <th key={c.key} scope="col" aria-sort={dir ?? "none"}>
                      {c.sortable ? (
                        <button type="button" onClick={() => { setCursor(null); setStack([]); setSort(sort === c.key ? `-${c.key}` : c.key); }}>
                          {c.label} {dir === "ascending" ? "▲" : dir === "descending" ? "▼" : ""}
                        </button>
                      ) : c.label}
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={rowKey ? rowKey(r) : String(r.id ?? i)}>
                  {visible.map((c) => <td key={c.key}>{cell(r, c as TableColumn<Record<string, unknown>>)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(stack.length > 0 || next) && (
        <nav className="btn-row" aria-label="Pagination" style={{ marginTop: 12 }}>
          <button type="button" className="btn btn-ghost btn-sm" disabled={!stack.length} onClick={() => {
            const s = [...stack]; const prev = s.pop() ?? null; setStack(s); setCursor(prev);
          }}>Previous</button>
          <button type="button" className="btn btn-ghost btn-sm" disabled={!next} onClick={() => { setStack([...stack, cursor]); setCursor(next); }}>Next</button>
        </nav>
      )}
    </section>
  );
}

export { humanize };
