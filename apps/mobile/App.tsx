import { useCallback, useEffect, useState } from "react";
import { ActivityIndicator, Text, View } from "react-native";
import { NavigationContainer } from "@react-navigation/native";
import { createNativeStackNavigator } from "@react-navigation/native-stack";
import { StatusBar } from "expo-status-bar";
import { capabilities, logout, me as fetchMe, type Capabilities, type Me } from "./src/api/client";
import { getToken } from "./src/auth/secureStore";
import { clearQueue, pending } from "./src/offline/attendanceQueue";
import { AttendanceScreen } from "./src/screens/AttendanceScreen";
import { BusScreen } from "./src/screens/BusScreen";
import { ChildrenScreen } from "./src/screens/ChildrenScreen";
import { DriverScreen } from "./src/screens/DriverScreen";
import { FeesScreen } from "./src/screens/FeesScreen";
import { MessagesScreen } from "./src/screens/MessagesScreen";
import { HomeScreen } from "./src/screens/HomeScreen";
import { LoginScreen } from "./src/screens/LoginScreen";
import { colors } from "./src/theme";

type Stack = { Home: undefined; Attendance: undefined; Children: { title: string }; Fees: undefined; Bus: undefined; Messages: undefined; Driver: undefined; Placeholder: { title: string } };
const ROUTE: Record<string, keyof Stack> = { attendance: "Attendance", children: "Children", mystudies: "Children", fees: "Fees", transport: "Bus", notices: "Messages", driver: "Driver" };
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

  const has = (p: string) => !!caps?.permissions.includes(p);
  if (state === "loading") return <View style={{ flex: 1, justifyContent: "center" }}><ActivityIndicator color={colors.blue} /></View>;
  if (state === "out" || !me || !caps) return <LoginScreen onSignedIn={load} />;
  return (
    <NavigationContainer>
      <StatusBar style="dark" />
      <S.Navigator screenOptions={{ headerTintColor: colors.navy }}>
        <S.Screen name="Home" options={{ title: "Aakshara" }}>
          {({ navigation }) => (
            <HomeScreen me={me} caps={caps} pendingOps={queued} onSignOut={signOut}
              onOpen={(k) => {
                const r = ROUTE[k];
                if (r === "Children") navigation.navigate("Children", { title: k === "mystudies" ? "My studies" : "My children" });
                else if (r && r !== "Placeholder") navigation.navigate(r as "Attendance");
                else navigation.navigate("Placeholder", { title: k });
              }} />
          )}
        </S.Screen>
        <S.Screen name="Attendance">{() => <AttendanceScreen onQueued={async () => setQueued((await pending()).length)} />}</S.Screen>
        <S.Screen name="Children" options={({ route }) => ({ title: route.params.title })}>
          {() => <ChildrenScreen canAttendance={has("academics.attendance.read")} canDiary={has("academics.diary.read")} canResults={has("exams.result.read")} />}
        </S.Screen>
        <S.Screen name="Fees" component={FeesScreen} />
        <S.Screen name="Bus" options={{ title: "Bus status" }} component={BusScreen} />
        <S.Screen name="Messages" component={MessagesScreen} />
        <S.Screen name="Driver" options={{ title: "My trips" }} component={DriverScreen} />
        <S.Screen name="Placeholder" options={({ route }) => ({ title: route.params.title })}>
          {() => <View style={{ padding: 20 }}><Text>Not available in this build. Use the web app for this feature.</Text></View>}
        </S.Screen>
      </S.Navigator>
    </NavigationContainer>
  );
}
