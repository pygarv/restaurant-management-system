import { describe, expect, it, vi } from "vitest";
import { can, type StaffSession } from "./auth";
import { createApi, toApiError, errorMessage, ApiError } from "./client";
import { minutesSince, rupees } from "./format";
import { pathsForChannel, socketUrl } from "./realtime";
import { createStore } from "./store";

describe("format", () => {
  it("shows paise as rupees", () => {
    expect(rupees(12345600)).toBe("₹1,23,456");
    expect(rupees(0)).toBe("₹0");
  });
  it("counts minutes", () => {
    const now = Date.parse("2026-12-16T10:30:00Z");
    expect(minutesSince("2026-12-16T10:15:30Z", now)).toBe(14);
    expect(minutesSince("2026-12-16T11:00:00Z", now)).toBe(0);
  });
});

describe("store", () => {
  it("persists and notifies", () => {
    const mem = new Map<string, string>();
    const storage = { getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v), removeItem: (k: string) => void mem.delete(k) } as unknown as Storage;
    const store = createStore<{ a: number }>("k", () => storage);
    const seen = vi.fn();
    store.subscribe(seen);
    expect(store.get()).toBeNull();
    store.set({ a: 1 });
    expect(mem.get("k")).toBe('{"a":1}');
    expect(seen).toHaveBeenCalledTimes(1);
    store.set(null);
    expect(mem.has("k")).toBe(false);
  });
});

describe("permissions", () => {
  const session = { permissions: ["orders.write", "billing.*"] } as StaffSession;
  it("matches exact and area grants", () => {
    expect(can(session, "orders.write")).toBe(true);
    expect(can(session, "billing.refund")).toBe(true);
    expect(can(session, "reports.read")).toBe(false);
    expect(can(null, "orders.write")).toBe(false);
    expect(can({ permissions: ["*"] } as StaffSession, "anything.here")).toBe(true);
  });
});

describe("errors", () => {
  it("reads the server's error body", () => {
    const e = toApiError(409, { error: { code: "conflict", message: "Table is busy" } });
    expect(e).toBeInstanceOf(ApiError);
    expect([e.status, e.code, e.message]).toEqual([409, "conflict", "Table is busy"]);
    expect(errorMessage({ error: { code: "x", message: "Nope" } })).toBe("Nope");
    expect(toApiError(500, null).message).toBe("Request failed (500)");
  });
});

describe("realtime", () => {
  it("maps channels to the queries they affect", () => {
    expect(pathsForChannel("outlet:1:kitchen")).toContain("/api/v1/kitchen/board");
    expect(pathsForChannel("session:9")).toContain("/api/v1/guest/bill");
    expect(pathsForChannel("outlet:1:unknown")).toEqual([]);
  });
  it("builds the socket address", () => {
    const url = new URL(socketUrl("https://r.example", "tok", ["a", "b"], 7));
    expect(url.protocol).toBe("wss:");
    expect(url.pathname).toBe("/api/v1/ws");
    expect(url.searchParams.getAll("channel")).toEqual(["a", "b"]);
    expect(url.searchParams.get("after")).toBe("7");
  });
});

describe("client", () => {
  it("adds the token and retries once after a refresh", async () => {
    let token = "old";
    const calls: string[] = [];
    vi.stubGlobal("fetch", async (input: Request) => {
      calls.push(input.headers.get("authorization") ?? "none");
      return input.headers.get("authorization") === "Bearer new" ? Response.json({ ok: true }) : new Response("{}", { status: 401 });
    });
    const { fetchClient } = createApi({
      baseUrl: "http://t",
      getToken: () => token,
      refresh: async () => {
        token = "new";
        return "new";
      },
    });
    const { data } = await fetchClient.GET("/healthz" as never);
    expect(data).toEqual({ ok: true });
    expect(calls).toEqual(["Bearer old", "Bearer new"]);
    vi.unstubAllGlobals();
  });
  it("signs the user out when refresh fails", async () => {
    vi.stubGlobal("fetch", async () => new Response("{}", { status: 401 }));
    const out = vi.fn();
    const { fetchClient } = createApi({ baseUrl: "http://t", getToken: () => "x", refresh: async () => null, onUnauthorized: out });
    await fetchClient.GET("/healthz" as never);
    expect(out).toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});
