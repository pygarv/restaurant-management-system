import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClientProvider } from "@tanstack/react-query";
import { StaffScreen } from "../screens/Staff";
import { queryClient } from "../api";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); queryClient.clear(); });

describe("staff", () => {
  it("adds a person with pay in paise", async () => {
    const posts: { path: string; body: Record<string, unknown> }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (r: Request) => {
      const path = new URL(r.url).pathname;
      if (r.method === "POST") posts.push({ path, body: JSON.parse(await r.text()) });
      const data = path.endsWith("/roles") ? [{ id: "r1", name: "waiter", permissions: [], system: true, description: null }] : [];
      return new Response(JSON.stringify(data), { headers: { "content-type": "application/json" } });
    }));
    render(<QueryClientProvider client={queryClient}><StaffScreen /></QueryClientProvider>);
    await userEvent.click(await screen.findByRole("tab", { name: "People" }));
    await userEvent.type(await screen.findByLabelText("Name"), "Asha");
    await userEvent.type(screen.getByLabelText(/Pay in rupees/), "18000");
    await screen.findByRole("option", { name: "waiter" });
    await userEvent.click(screen.getByRole("button", { name: "Add person" }));
    const sent = posts.find((p) => p.path === "/api/v1/staff");
    expect(sent?.body).toMatchObject({ name: "Asha", role: "waiter", profile: { base_pay: 1800000, employment: "monthly" } });
  });
});
