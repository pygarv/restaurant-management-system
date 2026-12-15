import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { staffAuth } from "@rms/api";
import { Login } from "../screens/Login";
import { queryClient } from "../api";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); staffAuth.set(null); });

const wrap = () => render(<QueryClientProvider client={queryClient}><MemoryRouter><Login /></MemoryRouter></QueryClientProvider>);

describe("ops login", () => {
  it("shows the server's error on a bad password", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { return new Response(JSON.stringify({ error: { code: "bad_credentials", message: "Wrong email or password" } }), { status: 401, headers: { "content-type": "application/json" } }); }));
    wrap();
    await userEvent.type(screen.getByLabelText(/email|phone|identifier/i), "a@b.c");
    await userEvent.type(screen.getByLabelText(/password/i), "nope");
    await userEvent.click(screen.getByRole("button", { name: /sign in|log in/i }));
    expect(await screen.findByText(/wrong email or password/i)).toBeInTheDocument();
    expect(staffAuth.get()).toBeNull();
  });
});
