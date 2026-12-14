import { useState } from "react";
import { ActivityIndicator, Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import { ApiError, login, verifyMfa, type LoginOut } from "../api/client";
import { setToken } from "../auth/secureStore";
import { colors, radius, touch } from "../theme";

export function LoginScreen({ onSignedIn }: { onSignedIn: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [step, setStep] = useState<"creds" | "tenant" | "mfa">("creds");
  const [memberships, setMemberships] = useState<LoginOut["memberships"]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(tenant?: string) {
    setBusy(true); setError(null);
    try {
      const out = await login(email.trim(), password, tenant);
      if (!out.token) throw new Error("No session token returned");
      await setToken(out.token);
      if (!tenant && out.memberships.length > 1) { setMemberships(out.memberships); setStep("tenant"); return; }
      if (out.mfa_enrolment_required) { setError("Set up two-step verification on the web app first, then sign in here."); return; }
      if (out.mfa_required) { setStep("mfa"); return; }
      onSignedIn();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reach Aakshara. Check your connection.");
    } finally { setBusy(false); }
  }

  async function mfa() {
    setBusy(true); setError(null);
    try { await verifyMfa(code); onSignedIn(); } catch (e) { setError(e instanceof ApiError ? e.message : "Verification failed"); } finally { setBusy(false); }
  }

  return (
    <View style={s.wrap}>
      <Text accessibilityRole="header" style={s.h1}>{step === "mfa" ? "Verify it's you" : step === "tenant" ? "Choose institution" : "Sign in to Aakshara"}</Text>
      {step === "creds" && (
        <>
          <Text style={s.label} nativeID="email-l">Email</Text>
          <TextInput accessibilityLabelledBy="email-l" style={s.input} autoCapitalize="none" keyboardType="email-address" autoComplete="email" value={email} onChangeText={setEmail} />
          <Text style={s.label} nativeID="pw-l">Password</Text>
          <TextInput accessibilityLabelledBy="pw-l" style={s.input} secureTextEntry autoComplete="password" value={password} onChangeText={setPassword} />
          <Pressable accessibilityRole="button" style={s.cta} disabled={busy || !email || !password} onPress={() => submit()}>
            {busy ? <ActivityIndicator color={colors.navy} /> : <Text style={s.ctaText}>Sign in</Text>}
          </Pressable>
        </>
      )}
      {step === "tenant" && memberships.map((m) => (
        <Pressable key={m.tenant_slug} accessibilityRole="button" style={s.option} onPress={() => submit(m.tenant_slug)}>
          <Text style={s.optionText}>{m.tenant_name}</Text><Text style={s.meta}>{m.edition} · {m.roles.join(", ")}</Text>
        </Pressable>
      ))}
      {step === "mfa" && (
        <>
          <Text style={s.label} nativeID="code-l">6-digit code from your authenticator app</Text>
          <TextInput accessibilityLabelledBy="code-l" style={s.input} keyboardType="number-pad" autoComplete="one-time-code" maxLength={8} value={code} onChangeText={setCode} />
          <Pressable accessibilityRole="button" style={s.cta} disabled={busy || code.length < 6} onPress={mfa}><Text style={s.ctaText}>Verify</Text></Pressable>
        </>
      )}
      {error && <Text accessibilityRole="alert" style={s.error}>{error}</Text>}
    </View>
  );
}

const s = StyleSheet.create({
  wrap: { flex: 1, padding: 24, justifyContent: "center", backgroundColor: colors.tint, gap: 8 },
  h1: { fontSize: 26, fontWeight: "700", color: colors.navy, marginBottom: 12 },
  label: { color: colors.navy, fontWeight: "600" },
  input: { minHeight: touch, borderWidth: 1, borderColor: "#C9D4EA", borderRadius: radius.sm, paddingHorizontal: 12, backgroundColor: colors.white, color: colors.navy },
  cta: { minHeight: touch, borderRadius: radius.md, backgroundColor: colors.yellow, alignItems: "center", justifyContent: "center", marginTop: 12 },
  ctaText: { color: colors.navy, fontWeight: "700", fontSize: 16 },
  option: { minHeight: touch, padding: 12, borderRadius: radius.md, backgroundColor: colors.white },
  optionText: { color: colors.navy, fontWeight: "600" },
  meta: { color: colors.muted, fontSize: 12 },
  error: { color: colors.danger, marginTop: 8 },
});
