import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Text, View } from "react-native";
import { NavigationContainer } from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { StatusBar } from "expo-status-bar";
import { capabilities, logout, me as fetchMe, type Capabilities, type Me } from "./src/api/client";
import { getToken } from "./src/auth/secureStore";
import { clearQueue, pending } from "./src/offline/attendanceQueue";
import { AttendanceScreen } from "./src/screens/AttendanceScreen";
import { HomeScreen } from "./src/screens/HomeScreen";
import { LoginScreen } from "./src/screens/LoginScreen";
import { colors } from "./src/theme";

type Stack = { Home: undefined; Attendance: undefined; Placeholder: { title: string } };
const S = createNativeStackNavigator<Stack>();

export default function App() {
  const [state, setState] = useState<"loading" | "out" | "in">("loading");
  const [me, setMe] = useState<Me | null>(null);
  const [caps, setCaps] = useState<Capabilities | null>(null);
  const [queued, setQueued] = useState(0);

  const load = useCallback(async () => {
    if (!(await getToken())) { setState("out"); return; }
    try {
      const [m, c] = await Promise.all([fetchMe(), capabilities()]);
      setMe(m); setCaps(c); setQueued((await pending()).length); setState("in");
    } catch { setState("out"); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const signOut = async () => { await logout(); await clearQueue(); setMe(null); setCaps(null); setState("out"); };

  if (state === "loading") return <View style={{ flex: 1, justifyContent: "center" }}><ActivityIndicator color={colors.blue} /></View>;
  if (state === "out" || !me || !caps) return <LoginScreen onSignedIn={load} />;
  return (
    <NavigationContainer>
      <StatusBar style="dark" />
      <S.Navigator screenOptions={{ headerTintColor: colors.navy }}>
        <S.Screen name="Home" options={{ title: "Aakshara" }}>
          {({ navigation }) => (
            <HomeScreen me={me} caps={caps} pendingOps={queued} onSignOut={signOut}
              onOpen={(k) => (k === "attendance" ? navigation.navigate("Attendance") : navigation.navigate("Placeholder", { title: k }))} />
          )}
        </S.Screen>
        <S.Screen name="Attendance">{() => <AttendanceScreen onQueued={async () => setQueued((await pending()).length)} />}</S.Screen>
        <S.Screen name="Placeholder" options={({ route }) => ({ title: route.params.title })}>
          {() => <View style={{ padding: 20 }}><Text>Not available in this build. Use the web app for this feature.</Text></View>}
        </S.Screen>
      </S.Navigator>
    </NavigationContainer>
  );
}
