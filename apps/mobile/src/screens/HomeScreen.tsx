import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import type { Capabilities, Me } from "../api/client";
import { personaFor, TILES } from "../nav/roles";
import { colors, radius, touch } from "../theme";

/** Role home: tiles are filtered by persona, enabled feature state and permission. Nothing is shown speculatively. */
export function HomeScreen({ me, caps, onOpen, onSignOut, pendingOps }: { me: Me; caps: Capabilities; onOpen: (key: string) => void; onSignOut: () => void; pendingOps: number }) {
  const persona = personaFor(me.roles);
  const tiles = TILES.filter((t) => t.personas.includes(persona) && caps.features[t.feature]?.state === "enabled" && (!t.permission || caps.permissions.includes(t.permission)));
  return (
    <ScrollView contentContainerStyle={s.wrap}>
      <Text accessibilityRole="header" style={s.h1}>Hello, {me.name.split(" ")[0]}</Text>
      <Text style={s.meta}>{me.tenant?.name} · {persona}</Text>
      {pendingOps > 0 && <Text accessibilityRole="alert" style={s.banner}>{pendingOps} attendance mark(s) waiting to sync</Text>}
      <View style={s.grid}>
        {tiles.map((t) => (
          <Pressable key={t.key} accessibilityRole="button" style={s.tile} onPress={() => onOpen(t.key)}><Text style={s.tileText}>{t.label}</Text></Pressable>
        ))}
        {!tiles.length && <Text style={s.meta}>No mobile features are enabled for your role yet.</Text>}
      </View>
      <Pressable accessibilityRole="button" style={s.out} onPress={onSignOut}><Text style={s.outText}>Sign out</Text></Pressable>
    </ScrollView>
  );
}

const s = StyleSheet.create({
  wrap: { padding: 20, gap: 12, backgroundColor: colors.white, flexGrow: 1 },
  h1: { fontSize: 24, fontWeight: "700", color: colors.navy },
  meta: { color: colors.muted },
  banner: { backgroundColor: "#FFF4CC", color: colors.navy, padding: 12, borderRadius: radius.sm },
  grid: { flexDirection: "row", flexWrap: "wrap", gap: 12 },
  tile: { minHeight: 88, minWidth: touch, width: "47%", backgroundColor: colors.tint, borderRadius: radius.lg, padding: 16, justifyContent: "flex-end" },
  tileText: { color: colors.navy, fontWeight: "700" },
  out: { minHeight: touch, alignItems: "center", justifyContent: "center", borderRadius: radius.md, borderWidth: 1, borderColor: colors.navy, marginTop: 24 },
  outText: { color: colors.navy, fontWeight: "600" },
});
