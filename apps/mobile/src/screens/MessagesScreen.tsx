import { Text, View } from "react-native";
import { useApi } from "../api/useApi";
import { Empty, ErrorText, H1, Loading, Meta, Screen } from "../ui/kit";

type Msg = { id: string; event: string; text: string | null; created_at: string };

/** In-app messages: absence alerts, result notices and school messages. */
export function MessagesScreen() {
  const m = useApi<{ items: Msg[] }>("/connect/my-messages");
  if (m.loading) return <Loading />;
  if (m.error) return <Screen><ErrorText error={m.error} onRetry={m.reload} /></Screen>;
  return (
    <Screen>
      <H1>Messages</H1>
      {!m.data?.items.length ? <Empty title="No messages">Absence alerts, result notices and school messages appear here.</Empty> : m.data.items.map((x) => (
        <View key={x.id} style={{ paddingVertical: 8, gap: 2 }}>
          <Text>{x.text ?? x.event}</Text>
          <Meta>{new Date(x.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}</Meta>
        </View>
      ))}
    </Screen>
  );
}
