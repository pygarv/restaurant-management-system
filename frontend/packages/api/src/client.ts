import createFetchClient, { type Middleware } from "openapi-fetch";
import createClient from "openapi-react-query";
import type { paths } from "./schema";
import { staffAuth, type StaffSession } from "./auth";

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) {
    super(message);
  }
}

/** Turns the server's {error: {code, message}} body into an ApiError. */
export function toApiError(status: number, body: unknown): ApiError {
  const err = (body as { error?: { code?: string; message?: string } } | null)?.error;
  return new ApiError(status, err?.code ?? "error", err?.message ?? `Request failed (${status})`);
}

export interface ApiConfig {
  baseUrl?: string;
  /** Token for each request, for example the staff or guest token. */
  getToken: () => string | null;
  outletId?: () => string | null;
  /** Called on a 401 that could not be fixed by refreshing. */
  onUnauthorized?: () => void;
  refresh?: () => Promise<string | null>;
}

export function createApi(config: ApiConfig) {
  const originals = new WeakMap<Request, Request>();
  const middleware: Middleware = {
    onRequest({ request }) {
      originals.set(request, request.clone());
      const token = config.getToken();
      if (token) request.headers.set("Authorization", `Bearer ${token}`);
      const outlet = config.outletId?.();
      if (outlet) request.headers.set("X-Outlet-Id", outlet);
      return request;
    },
    async onResponse({ request, response }) {
      if (response.status !== 401) return response;
      const fresh = config.refresh ? await config.refresh() : null;
      const original = originals.get(request);
      if (fresh && original) {
        original.headers.set("Authorization", `Bearer ${fresh}`);
        return fetch(original);
      }
      config.onUnauthorized?.();
      return response;
    },
  };
  const fetchClient = createFetchClient<paths>({ fetch: (r) => globalThis.fetch(r), baseUrl: config.baseUrl ?? (typeof location === "undefined" ? "" : location.origin) });
  fetchClient.use(middleware);
  return { fetchClient, $api: createClient(fetchClient) };
}

let refreshing: Promise<string | null> | null = null;

/** Staff API with silent token refresh. One refresh at a time, however many calls fail together. */
export function createStaffApi(baseUrl?: string) {
  const refresh = () => {
    refreshing ??= (async () => {
      const session = staffAuth.get();
      if (!session) return null;
      const r = await fetch(`${baseUrl ?? ""}/api/v1/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: session.refresh }),
      });
      if (!r.ok) return null;
      const body = (await r.json()) as { access_token: string; refresh_token: string };
      staffAuth.set({ ...session, access: body.access_token, refresh: body.refresh_token } satisfies StaffSession);
      return body.access_token;
    })().finally(() => {
      refreshing = null;
    });
    return refreshing;
  };
  return createApi({
    baseUrl,
    getToken: () => staffAuth.get()?.access ?? null,
    outletId: () => staffAuth.get()?.outletId ?? null,
    refresh,
    onUnauthorized: () => staffAuth.set(null),
  });
}

/** Calls an openapi-fetch request and throws ApiError instead of returning {error}. */
export async function unwrap<T>(p: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await p;
  if (error !== undefined || data === undefined) {
    if (response.ok) return undefined as T;
    throw toApiError(response.status, error);
  }
  return data;
}

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e && typeof e === "object" && "error" in e) return toApiError(0, e).message;
  return e instanceof Error ? e.message : "Something went wrong";
}
