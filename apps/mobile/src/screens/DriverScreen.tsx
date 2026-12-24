import { useState } from "react";
import { Text, TextInput, View } from "react-native";
import { api } from "../api/client";
import { useApi } from "../api/useApi";
import { colors, radius } from "../theme";
import { Button, Card, Empty, ErrorText, H1, H2, k, Loading, Meta, Screen } from "../ui/kit";

type Dir = "pickup" | "drop";
type Trip = { id: string; status: string; exception_note: string | null };
type Rider = { student_id: string; name: string; stop: string | null; sequence: number; last: Partial<Record<Dir, string | null>> };
type Route = { route_id: string; code: string; name: string; stops: { id: string; name: string; sequence: number; pickup_time: string | null }[];
  trips: Partial<Record<Dir, Trip>>; riders: Rider[] };
type Mine = { day: string; routes: Route[] };

const ref = () => `drv-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

/** Driver app: today's routes, start and finish each trip, tick riders on and off, report a problem.
 * Only the driver's own routes and riders' names and stops are shown; no phone numbers or addresses. */
export function DriverScreen() {
  const m = useApi<Mine>("/campus/transport/my-trips");
  const [dir, setDir] = useState<Dir>(new Date().getHours() < 12 ? "pickup" : "drop");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");

  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setErr(null);
    try { await fn(); await m.reload(); } catch (e) { setErr(e); } finally { setBusy(false); }
  }
  if (m.loading && !m.data) return <Loading />;
  if (m.error) return <Screen><ErrorText error={m.error} onRetry={m.reload} /></Screen>;
  const routes = m.data?.routes ?? [];
  if (!routes.length) return <Screen><Empty title="No routes today">Ask the transport office to assign you to a route.</Empty></Screen>;

  return (
    <Screen>
      <H1>My trips · {m.data?.day}</H1>
      <View style={k.row} accessibilityRole="tablist">
        {(["pickup", "drop"] as Dir[]).map((d) => (
          <Button key={d} label={d === "pickup" ? "Morning pickup" : "Afternoon drop"} kind={dir === d ? "primary" : "ghost"} onPress={() => setDir(d)}
            accessibilityLabel={`${d === "pickup" ? "Morning pickup" : "Afternoon drop"}${dir === d ? ", selected" : ""}`} />
        ))}
      </View>
      {err ? <ErrorText error={err} /> : null}
      {routes.map((r) => {
        const t = r.trips[dir];
        const running = t?.status === "running" || t?.status === "exception";
        const onKind = dir === "pickup" ? "board" : "alight";
        const done = r.riders.filter((x) => x.last[dir] === onKind).length;
        return (
          <Card key={r.route_id}>
            <H2>{r.code} · {r.name}</H2>
            <Meta>{r.stops.length} stops · {r.riders.length} riders{t ? ` · trip ${t.status}` : " · not started"}{running ? ` · ${done}/${r.riders.length} ${dir === "pickup" ? "on board" : "dropped"}` : ""}</Meta>
            {t?.exception_note ? <Text style={{ color: colors.danger }}>Problem reported: {t.exception_note}</Text> : null}
            {!t && <Button label="Start trip" disabled={busy} onPress={() => run(async () => {
              const created = await api<{ id: string }>("/campus/transport/trips", { body: { route_id: r.route_id, day: m.data!.day, direction: dir } });
              await api(`/campus/transport/trips/${created.id}/status`, { body: { status: "running" } });
            })} />}
            {t && t.status === "scheduled" && <Button label="Start trip" disabled={busy} onPress={() => run(() => api(`/campus/transport/trips/${t.id}/status`, { body: { status: "running" } }))} />}
            {running && r.riders.map((x) => {
              const state = x.last[dir];
              return (
                <View key={x.student_id} style={{ flexDirection: "row", alignItems: "center", gap: 8, paddingVertical: 4 }}>
                  <View style={{ flex: 1 }}>
                    <Text style={{ fontWeight: "700", color: colors.navy }}>{x.name}</Text>
                    <Meta>{x.stop ?? "No stop"}{state ? ` · ${state === "board" ? "on board" : "got off"}` : ""}</Meta>
                  </View>
                  <Button label="On" kind={state === "board" ? "primary" : "ghost"} disabled={busy || state === "board"} accessibilityLabel={`${x.name} got on`}
                    onPress={() => run(() => api(`/campus/transport/trips/${t!.id}/boarding`, { body: { student_id: x.student_id, kind: "board", event_ref: ref(), occurred_at: new Date().toISOString() } }))} />
                  <Button label="Off" kind={state === "alight" ? "primary" : "ghost"} disabled={busy || state === "alight"} accessibilityLabel={`${x.name} got off`}
                    onPress={() => run(() => api(`/campus/transport/trips/${t!.id}/boarding`, { body: { student_id: x.student_id, kind: "alight", event_ref: ref(), occurred_at: new Date().toISOString() } }))} />
                </View>
              );
            })}
            {running && (
              <>
                <Button label="Finish trip" disabled={busy} onPress={() => run(() => api(`/campus/transport/trips/${t!.id}/status`, { body: { status: "completed" } }))} />
                <TextInput accessibilityLabel="Problem on this trip" placeholder="Breakdown, delay, road closed…" value={note} onChangeText={setNote}
                  style={{ minHeight: 44, borderWidth: 1, borderColor: colors.muted, borderRadius: radius.sm, paddingHorizontal: 12 }} />
                <Button label="Report a problem" kind="danger" disabled={busy || note.trim().length < 3} onPress={() => run(async () => {
                  await api(`/campus/transport/trips/${t!.id}/status`, { body: { status: "exception", note: note.trim() } }); setNote("");
                })} />
              </>
            )}
          </Card>
        );
      })}
      <Button label="Refresh" kind="ghost" onPress={m.reload} />
    </Screen>
  );
}
