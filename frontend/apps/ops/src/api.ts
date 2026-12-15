import { QueryClient } from "@tanstack/react-query";
import { createStaffApi, errorMessage, staffAuth } from "@rms/api";

export const { fetchClient, $api } = createStaffApi();

export const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, staleTime: 5_000, refetchOnWindowFocus: true } },
});

export { errorMessage };

/** Refresh every cached query whose path starts with one of the given paths. */
export function refresh(...paths: string[]) {
  void queryClient.invalidateQueries({
    predicate: (q) => typeof q.queryKey[1] === "string" && paths.some((p) => (q.queryKey[1] as string).startsWith(`/api/v1${p}`)),
  });
}

/** Downloads a file that needs the sign-in token, such as a CSV or PDF. */
export async function download(path: string, filename: string) {
  const s = staffAuth.get();
  const r = await fetch(path, { headers: { Authorization: `Bearer ${s?.access ?? ""}`, "X-Outlet-Id": s?.outletId ?? "" } });
  if (!r.ok) throw new Error(`Download failed (${r.status})`);
  const url = URL.createObjectURL(await r.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  a.click();
  URL.revokeObjectURL(url);
}

import type { UseQueryResult } from "@tanstack/react-query";

/** For endpoints the server does not describe in detail. The caller states the shape. */
export function useLoose<T>(path: string, query?: Record<string, unknown>): UseQueryResult<T> {
  return $api.useQuery("get", path as never, { params: { query } } as never) as unknown as UseQueryResult<T>;
}

export async function send(method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<unknown> {
  const s = staffAuth.get();
  const r = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${s?.access ?? ""}`, "X-Outlet-Id": s?.outletId ?? "" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await r.text();
  const data = text ? JSON.parse(text) : null;
  if (!r.ok) throw new Error(data?.error?.message ?? `Request failed (${r.status})`);
  return data;
}
