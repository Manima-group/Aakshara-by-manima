import { Text, View } from "react-native";
import { useApi } from "../api/useApi";
import { colors } from "../theme";
import { Card, Empty, ErrorText, H1, H2, Loading, Meta, rupees, Screen } from "../ui/kit";

type Line = { id: string; fee_head: string; description: string; collectible_minor: number; due_date: string | null };
type Balance = { due_minor: number; overdue_minor: number; paid_minor: number; advance_minor: number };
type Summary = { students: { student_id: string; name: string; balance: Balance; open_lines: Line[] }[] };

/** Fee balance per child. Paying stays on the web portal until Manima switches live payments on. */
export function FeesScreen() {
  const s = useApi<Summary>("/finance/guardian/fee-summary");
  if (s.loading) return <Loading />;
  if (s.error) return <Screen><ErrorText error={s.error} onRetry={s.reload} /></Screen>;
  if (!s.data?.students.length) return <Screen><Empty title="No fees to show" /></Screen>;
  return (
    <Screen>
      <H1>Fees</H1>
      {s.data.students.map((c) => (
        <Card key={c.student_id}>
          <H2>{c.name}</H2>
          <Text style={{ fontSize: 24, fontWeight: "700", color: c.balance.overdue_minor ? colors.danger : colors.navy }}>{rupees(c.balance.due_minor)} due</Text>
          {c.balance.overdue_minor > 0 && <Text style={{ color: colors.danger }}>{rupees(c.balance.overdue_minor)} is overdue</Text>}
          <Meta>Paid so far {rupees(c.balance.paid_minor)}{c.balance.advance_minor ? ` · advance ${rupees(c.balance.advance_minor)}` : ""}</Meta>
          {c.open_lines.map((l) => (
            <View key={l.id} style={{ flexDirection: "row", justifyContent: "space-between", paddingVertical: 4 }}>
              <Text style={{ flex: 1 }}>{l.description}{l.due_date ? ` · due ${l.due_date}` : ""}</Text>
              <Text style={{ fontWeight: "700" }}>{rupees(l.collectible_minor)}</Text>
            </View>
          ))}
        </Card>
      ))}
      <Meta>To pay or download receipts, open the parent portal on the web.</Meta>
    </Screen>
  );
}
