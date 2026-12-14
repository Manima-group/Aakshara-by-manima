export type Me = {
  user: { id: string; email: string; name: string };
  is_platform: boolean;
  platform_roles: string[];
  mfa_verified: boolean;
  mfa_enabled: boolean;
  privileged: boolean;
  roles: string[];
  csrf_token: string;
  tenant: null | { id: string; slug: string; name: string; edition: "school" | "college"; lifecycle: string; branding: Record<string, string>; is_demo: boolean };
  memberships: { tenant_slug: string; tenant_name: string; edition: string; roles: string[] }[];
};

export type FeatureState = { state: string; reason: string; provider_state: string | null; name: string; domain: string };
export type Capabilities = {
  config_version: number | null;
  edition?: string;
  features: Record<string, FeatureState>;
  permissions: string[];
  roles?: string[];
};

export type Page<T> = { items: T[]; next_cursor: string | null; total: number; scope?: string };
