import type { ReactNode } from "react";
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { colors, radius, touch } from "../theme";

/** Small shared building blocks so every mobile screen has the same loading, error and empty states. */
export function Screen({ children }: { children: ReactNode }) {
  return <ScrollView contentContainerStyle={k.wrap}>{children}</ScrollView>;
}
export function H1({ children }: { children: ReactNode }) {
  return <Text accessibilityRole="header" style={k.h1}>{children}</Text>;
}
export function H2({ children }: { children: ReactNode }) {
  return <Text accessibilityRole="header" style={k.h2}>{children}</Text>;
}
export function Card({ children }: { children: ReactNode }) {
  return <View style={k.card}>{children}</View>;
}
export function Meta({ children }: { children: ReactNode }) {
  return <Text style={k.meta}>{children}</Text>;
}
export function Loading() {
  return <View style={{ padding: 24 }}><ActivityIndicator color={colors.blue} accessibilityLabel="Loading" /></View>;
}
export function ErrorText({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const msg = error instanceof Error ? error.message : "Something went wrong";
  return (
    <View style={k.err} accessibilityRole="alert">
      <Text style={{ color: colors.danger }}>{msg}</Text>
      {onRetry && <Button label="Try again" kind="ghost" onPress={onRetry} />}
    </View>
  );
}
export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <View style={k.empty}><Text style={k.h2}>{title}</Text>{children ? <Text style={k.meta}>{children}</Text> : null}</View>;
}
export function Button({ label, onPress, kind = "primary", disabled, accessibilityLabel }: { label: string; onPress: () => void; kind?: "primary" | "ghost" | "danger"; disabled?: boolean; accessibilityLabel?: string }) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={accessibilityLabel} accessibilityState={{ disabled: !!disabled }} disabled={disabled} onPress={onPress}
      style={[k.btn, kind === "primary" ? k.btnPrimary : kind === "danger" ? k.btnDanger : k.btnGhost, disabled && { opacity: 0.5 }]}>
      <Text style={[k.btnText, kind === "danger" && { color: colors.white }]}>{label}</Text>
    </Pressable>
  );
}
export const rupees = (minor: number) => `₹${(minor / 100).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export const k = StyleSheet.create({
  wrap: { padding: 20, gap: 12, backgroundColor: colors.white, flexGrow: 1 },
  h1: { fontSize: 22, fontWeight: "700", color: colors.navy },
  h2: { fontSize: 17, fontWeight: "700", color: colors.navy },
  meta: { color: colors.muted },
  card: { backgroundColor: colors.tint, borderRadius: radius.lg, padding: 16, gap: 8 },
  err: { padding: 12, gap: 8, borderRadius: radius.sm, borderWidth: 1, borderColor: colors.danger },
  empty: { padding: 16, gap: 6 },
  btn: { minHeight: touch, borderRadius: radius.md, paddingHorizontal: 16, alignItems: "center", justifyContent: "center" },
  btnPrimary: { backgroundColor: colors.yellow },
  btnGhost: { borderWidth: 1, borderColor: colors.blue, backgroundColor: colors.white },
  btnDanger: { backgroundColor: colors.danger },
  btnText: { color: colors.navy, fontWeight: "700" },
  row: { flexDirection: "row", flexWrap: "wrap", gap: 8, alignItems: "center" },
});
