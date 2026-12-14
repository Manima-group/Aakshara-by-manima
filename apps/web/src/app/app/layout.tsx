import { AppShell } from "@/components/app/AppShell";
import { SessionProvider } from "@/lib/session";

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <SessionProvider require="tenant">
      <AppShell>{children}</AppShell>
    </SessionProvider>
  );
}
