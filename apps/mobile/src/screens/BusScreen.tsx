import { Text } from "react-native";
import { useApi } from "../api/useApi";
import { Button, Card, Empty, ErrorText, H1, H2, Loading, Meta, Screen } from "../ui/kit";

type Status = { student_id: string; student_name: string; allocated: boolean; route?: { code: string; name: string }; stop?: { name: string; pickup_time: string | null };
  trips_today?: { direction: string; status: string }[]; last_boarding?: { kind: string; at: string } | null;
  location?: { state: string; last_seen?: string } };

const LOC: Record<string, string> = { live: "Bus location is live", stale: "Bus location is out of date", unavailable: "No bus location yet today", not_enabled: "Live bus location is not switched on" };

/** Bus status for each child: route, stop, today's trips and the last boarding event. */
export function BusScreen() {
  const s = useApi<Status[]>("/campus/transport/my-children/status");
  if (s.loading) return <Loading />;
  if (s.error) return <Screen><ErrorText error={s.error} onRetry={s.reload} /></Screen>;
  if (!s.data?.length) return <Screen><Empty title="No children on school transport" /></Screen>;
  return (
    <Screen>
      <H1>Bus status</H1>
      {s.data.map((c) => (
        <Card key={c.student_id}>
          <H2>{c.student_name}</H2>
          {!c.allocated ? <Meta>Not on a school bus.</Meta> : (
            <>
              <Text>{c.route?.code} · {c.route?.name}</Text>
              <Meta>Stop {c.stop?.name}{c.stop?.pickup_time ? ` · pickup ${c.stop.pickup_time}` : ""}</Meta>
              {(c.trips_today ?? []).map((t) => <Text key={t.direction}>{t.direction === "pickup" ? "Morning pickup" : "Afternoon drop"}: {t.status}</Text>)}
              {c.last_boarding ? <Text>Last: {c.last_boarding.kind === "board" ? "boarded" : "got off"} at {new Date(c.last_boarding.at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}</Text> : <Meta>No boarding recorded today.</Meta>}
              {c.location && <Meta>{LOC[c.location.state] ?? c.location.state}</Meta>}
            </>
          )}
        </Card>
      ))}
      <Button label="Refresh" kind="ghost" onPress={s.reload} />
    </Screen>
  );
}
