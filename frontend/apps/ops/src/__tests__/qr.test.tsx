import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { QrSheet, guestAppUrl } from "../screens/QrSheet";
import { queryClient } from "../api";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.unstubAllEnvs(); queryClient.clear(); });

describe("QR sheet", () => {
  it("shows one code per active table", async () => {
    const tables = [
      { id: "1", number: 1, label: null, qr_token: "tok00001", active: true, seats: 2, needs_cleaning: false, section_id: null, pos_x: null, pos_y: null },
      { id: "2", number: 2, label: null, qr_token: "tok00002", active: false, seats: 2, needs_cleaning: false, section_id: null, pos_x: null, pos_y: null },
    ];
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(tables), { headers: { "content-type": "application/json" } })));
    render(<QueryClientProvider client={queryClient}><QrSheet /></QueryClientProvider>);
    expect(await screen.findByText("Table 1")).toBeInTheDocument();
    expect(screen.queryByText("Table 2")).toBeNull();
    expect(await screen.findByAltText(/\/t\/tok00001$/)).toBeInTheDocument();
  });

  it("points the codes at the guest app", () => {
    expect(guestAppUrl("https://ops.tadka.in")).toBe("https://tadka.in");
    vi.stubEnv("VITE_GUEST_ORIGIN", "/guest");
    expect(guestAppUrl("https://servo.onrender.com")).toBe("https://servo.onrender.com/guest");
    vi.stubEnv("VITE_GUEST_ORIGIN", "https://order.tadka.in/");
    expect(guestAppUrl("https://ops.tadka.in")).toBe("https://order.tadka.in");
  });
});
