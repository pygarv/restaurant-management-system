import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClientProvider } from "@tanstack/react-query";
import { Setup } from "../screens/Setup";
import { queryClient } from "../api";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); queryClient.clear(); });

describe("setup", () => {
  it("lists sections and adds tables in bulk", async () => {
    const calls: { url: string; body: string }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (r: Request) => {
      const body = r.method === "POST" ? await r.text() : "";
      calls.push({ url: new URL(r.url).pathname, body });
      const data = r.url.includes("/sections") ? [{ id: "s1", name: "Main hall", active: true, sort_order: 1 }] : r.url.includes("/tables/bulk") ? [] : [];
      return new Response(JSON.stringify(data), { headers: { "content-type": "application/json" } });
    }));
    render(<QueryClientProvider client={queryClient}><Setup /></QueryClientProvider>);
    expect((await screen.findAllByText("Main hall")).length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole("button", { name: "Add tables" }));
    const bulk = calls.find((c) => c.url.endsWith("/tables/bulk"));
    expect(bulk && JSON.parse(bulk.body)).toMatchObject({ count: 4, seats: 4 });
  });
});
