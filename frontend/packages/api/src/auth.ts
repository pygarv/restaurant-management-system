import { createStore } from "./store";

export interface Outlet { id: string; code: string; name: string }
export interface StaffSession {
  access: string;
  refresh: string;
  outletId: string;
  outlets: Outlet[];
  role: string;
  permissions: string[];
  user: { id: string; name: string };
}
export interface GuestSession {
  token: string;
  sessionId: string;
  outlet: { code: string; name: string };
  table: { id: string; number: number };
}

export const staffAuth = createStore<StaffSession>("rms.staff");
export const guestAuth = createStore<GuestSession>("rms.guest");
export const deviceToken = createStore<string>("rms.device");

export function can(session: StaffSession | null, permission: string): boolean {
  if (!session) return false;
  const [area] = permission.split(".");
  return session.permissions.some((p) => p === "*" || p === permission || p === `${area}.*`);
}
