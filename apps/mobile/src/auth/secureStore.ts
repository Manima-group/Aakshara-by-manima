import * as SecureStore from "expo-secure-store";

/** Session token lives only in the OS keystore (Keychain / Android Keystore), never in AsyncStorage. */
const KEY = "aakshara.session";

export const getToken = () => SecureStore.getItemAsync(KEY);
export const setToken = (t: string) => SecureStore.setItemAsync(KEY, t, { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY });
export const clearToken = () => SecureStore.deleteItemAsync(KEY);
