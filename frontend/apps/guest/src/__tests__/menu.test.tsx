import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, cleanup, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { Menu } from "../screens/Menu";
import { CartProvider } from "../cart";
import { queryClient } from "../api";

const menu = [
  {
    id: "c1", name: "Starters",
    items: [
      { id: "i1", name: "Paneer Tikka", description: "", veg: true, price: 29000, effective_price: 29000, orderable: true, available: true, unavailable_reason: null, variants: [], modifier_groups: [] },
      { id: "i2", name: "Chicken Tikka", description: "", veg: false, price: 33000, effective_price: 33000, orderable: false, available: false, unavailable_reason: "Sold out", variants: [], modifier_groups: [] },
    ],
  },
];

afterEach(() => { cleanup(); vi.unstubAllGlobals(); queryClient.clear(); });

describe("guest menu", () => {
  it("shows live dishes, hides add on sold-out items and filters veg", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { return new Response(JSON.stringify(menu), { headers: { "content-type": "application/json" } }); }));
    render(<QueryClientProvider client={queryClient}><MemoryRouter><CartProvider><Menu /></CartProvider></MemoryRouter></QueryClientProvider>);
    expect(await screen.findByText("Paneer Tikka")).toBeInTheDocument();
    expect(screen.getByText("Sold out")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add Chicken Tikka" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Add Paneer Tikka" }));
    await waitFor(() => expect(screen.getByText(/1 items/)).toBeInTheDocument());
    await userEvent.click(screen.getByRole("button", { name: "Veg only" }));
    expect(screen.queryByText("Chicken Tikka")).toBeNull();
  });
});
