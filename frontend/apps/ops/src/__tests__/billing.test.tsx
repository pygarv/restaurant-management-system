import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClientProvider } from "@tanstack/react-query";
import { Billing } from "../screens/Billing";
import { queryClient } from "../api";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); queryClient.clear(); });

const summary = { bills_paid: 3, by_method: {}, cgst: 0, closed: false, day: "2026-12-15", discount: 0, expected_cash: 150000, gross: 300000, open_sessions: 0, refunds: 0, round_off: 0, service_charge: 0, sgst: 0, taxable: 0, tips: 0, unsettled_bills: 0 };

describe("day close", () => {
  it("sends the counted cash in paise", async () => {
    const posts: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn(async (r: Request) => {
      const path = new URL(r.url).pathname;
      if (r.method === "POST") posts.push({ path, body: JSON.parse(await r.text()) });
      const data = path.endsWith("/day-summary") || path.endsWith("/day-close") ? summary : [];
      return new Response(JSON.stringify(data), { headers: { "content-type": "application/json" } });
    }));
    render(<QueryClientProvider client={queryClient}><Billing /></QueryClientProvider>);
    await userEvent.type(await screen.findByLabelText(/cash counted/i), "1500.50");
    await userEvent.click(screen.getByRole("button", { name: "Close day" }));
    expect(posts).toContainEqual({ path: "/api/v1/billing/day-close", body: { counted_cash: 150050, force: false, note: null } });
  });
});
