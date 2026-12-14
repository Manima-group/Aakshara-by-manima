# Aakshara mobile (Expo skeleton)

Role-aware companion app for teachers, guardians, students and staff. It talks to the same `/api/v1` as the web
app using a bearer session (`client: "mobile"` at login) stored only in the OS keystore via `expo-secure-store`.

## What is here
- `src/api/client.ts` typed client (login, MFA verify, `/me`, `/me/capabilities`, logout). No response caching.
- `src/nav/roles.ts` persona selection from server roles; home tiles filtered by feature state + permission.
- `src/offline/attendanceQueue.ts` offline attendance queue (AsyncStorage, ids + status only) replayed to
  `POST /api/v1/academics/attendance/sync` (idempotent `op_id`, stale `base_version` reported as conflict). Cleared on sign-out.
- Screens: Login (+ tenant chooser, MFA), Home, Attendance. Other tiles show "Not available in this build".

## Native prerequisites
- Node 20+ and npm; `npx expo` (no global install needed).
- Android: Android Studio with SDK Platform 35+, an emulator or device, JDK 17. The emulator reaches the host API at `http://10.0.2.2:8000` (see `app.json` `extra.apiOrigin`).
- iOS (macOS only): Xcode 16+, CocoaPods, iOS 16+ simulator.
- MFA enrolment happens on the web app; privileged users need an authenticator app.

## Commands
```bash
npm install
npx tsc --noEmit      # typecheck (CI gate)
npx expo start        # dev server; press a / i for emulator
```
Not yet built or run on a device in CI; release signing, push notifications and biometrics are out of scope for this skeleton.
